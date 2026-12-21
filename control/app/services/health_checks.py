"""The node health watch's checks, run once, as data — M43.1.

WHAT: one pass of every check against one node (or the whole fleet), returned as a list of
      ``CheckResult``: which node, which check, at which level, what came out and why.
      Nothing is scheduled, remembered, thresholded or announced here: a pass returns its
      results and stops.
WHY:  on 2026-12-13 a leaf was unreachable as a whole IP and nothing said so, while the one
      surviving hop flow carried every entry user. The checks are what would have said it:
      the transports' ports and handshakes (plain level), a real tunnel through each
      transport with the watch's own credential (inside level), the entry's hop, and SSH,
      because a node that cannot be reached cannot be rotated away from.
HOW:  everything is read from the node records: the address, the enabled user-facing rows
      and the ports in their parameters, the SSH target, the hop ends. Nothing is
      hardcoded; the ceilings and the prober's address come from ``Settings``. What
      "handshake completes" and "read the hop" mean is declared by each transport's own
      package (``TransportMeta.handshake`` and ``.hop_question``), so there is no
      ``if transport ==`` here.

      THREE OUTCOMES, ``PASS``, ``FAIL`` and ``UNKNOWN``, which is M22's lesson: could not
      ask is not no. An SSH failure leaves the hop reading ``UNKNOWN`` (HW-9) rather than a
      guessed hop failure; a node never applied with the watch's credential leaves the
      inside check ``UNKNOWN`` (HW-27).

      EVERY REASON IS A MEMBER OF ``Reason``, a closed vocabulary, and no result carries
      free text. That is HW-22 by construction: an exception message can quote a host, a
      credential or a destination, and nothing here puts one into a value that is stored,
      logged or sent. The ``transport`` on a result is the row's own config name, a label
      the operator chose for a node's configuration, not a destination.

      RELATION TO ``services/health.py``, decided here because the spec left it to this step:
      the watch does NOT call ``check_node`` and writes none of ``last_probe_*``. That
      column holds the operator's reading of the apply-side probe, and a watch result
      written there would make the Nodes screen say two things in one place. The remeasure
      loop is left as it is; whether the schedule step retires it is that step's call.
"""

import asyncio
import dataclasses
import datetime
import enum
import ipaddress
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control.app.errors import DomainError
from control.app.models import Node, NodeState, NodeTransport, TransportPurpose
from control.app.services import apply, nodes, placement, probe_credentials, relay, transports
from control.app.services.prober import Prober, TunnelRequest
from control.app.settings import Settings
from edge.bootstrap import NodeConnection, NodeUnreachable
from edge.health import reach
from edge.registry import HopReading, Layer4, SubscriptionFormat, TransportMeta, discover, profile

# HW-10: the watch dials these and no others. A draft was never put in service and a
# retired node's host is usually gone, so a result about either would describe a node
# nobody runs.
WATCHED = (NodeState.ACTIVE, NodeState.DEGRADED)


class Level(enum.StrEnum):
    """Which kind of failure a result is."""

    # The address and the port: it answers, and the transport's handshake completes.
    PLAIN = "plain"
    # A real client through the protocol: the tunnel carries traffic.
    INSIDE = "inside"


class Check(enum.StrEnum):
    PORT = "port"
    HANDSHAKE = "handshake"
    TUNNEL = "tunnel"
    # Read off the entry's hop interface over SSH. Level INSIDE: it is the protocol's own
    # state (a handshake and moving bytes) and not the address answering.
    HOP = "hop"
    SSH = "ssh"


class Outcome(enum.StrEnum):
    PASS = "pass"
    FAIL = "fail"
    # Could not ask: not a failure, and different from FAIL on purpose.
    UNKNOWN = "unknown"


class Reason(enum.StrEnum):
    """Why a result came out as it did. Closed: no result carries free text."""

    OK = "ok"
    NO_ANSWER = "no-answer"
    NO_HANDSHAKE = "no-handshake"
    # The port is UDP only: nothing a plain client can ask of it without a handshake.
    NOT_A_TCP_PORT = "not-a-tcp-port"
    NO_PORT_ON_RECORD = "no-port-on-record"
    NOT_ANSWERING = "port-did-not-accept"
    NO_HANDSHAKE_NAME = "no-handshake-name"
    TRANSPORT_NOT_INSTALLED = "transport-not-installed"
    NOT_PLACED = "probe-credential-not-placed"
    NO_PROBER = "no-prober-configured"
    NO_FETCH_URL = "no-fetch-url-configured"
    NOT_RENDERABLE = "client-not-renderable"
    PROBER_UNAVAILABLE = "prober-unavailable"
    FETCH_FAILED = "fetch-failed-inside-the-tunnel"
    WRONG_EXIT = "exit-address-is-not-the-exit-nodes"
    NO_EXPECTED_EXIT = "no-expected-exit"
    EXIT_UNKNOWN = "exit-address-unreadable"
    SSH_NOT_CONFIGURED = "ssh-not-configured"
    SSH_UNREACHABLE = "ssh-unreachable"
    HOP_UNREADABLE = "hop-unreadable"
    HOP_NOT_DECLARED = "hop-not-readable-by-this-transport"
    HOP_NEVER_SHOOK_HANDS = "hop-never-handshook"
    HOP_HANDSHAKE_STALE = "hop-handshake-stale"
    HOP_BYTES_STILL = "hop-bytes-not-moving"


@dataclasses.dataclass(frozen=True)
class CheckResult:
    """One check's result for this pass. Names no user, credential or destination."""

    node_id: str
    check: Check
    level: Level
    outcome: Outcome
    reason: Reason
    # The config name of the row the check ran against, or ``None`` for a check about the
    # node itself (SSH).
    transport: str | None = None


@dataclasses.dataclass(frozen=True)
class NodeReport:
    """Everything one pass learned about one node."""

    node_id: str
    at: datetime.datetime
    results: tuple[CheckResult, ...]
    # The hop interface's aggregate reading, kept so the next pass can tell whether bytes
    # moved. Three numbers: no peer key, no endpoint.
    hop: HopReading | None = None

    def failing(self) -> tuple[CheckResult, ...]:
        return tuple(r for r in self.results if r.outcome is Outcome.FAIL)


def _result(node: Node, check, level, outcome, reason, transport=None) -> CheckResult:
    return CheckResult(node.id, check, level, outcome, reason, transport)


# --- the plain level ---------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class _Row:
    """What one user-facing row needs, read before any network call.

    Everything that touches the session is done up front, because one ``AsyncSession``
    cannot be used from two tasks at once and the network calls run together.
    """

    config_name: str
    meta: TransportMeta | None
    port: int | None
    server_name: str | None
    tunnel: TunnelRequest | Reason
    expected_exit: str | None
    bound_hop_id: str | None = None


async def _expected_exit(session: AsyncSession, node: Node) -> str | None:
    """The record address of the node this one's traffic is meant to leave from (HW-5).

    For an entry with a hop, the hop's far node; for a leaf, itself.
    """
    result = await session.execute(
        select(NodeTransport)
        .where(NodeTransport.node_id == node.id)
        .where(NodeTransport.dedicated.is_(False))
        .where(NodeTransport.purpose == TransportPurpose.RELAY_ENTRY)
        .order_by(NodeTransport.config_name)
    )
    ends = [end for end in result.scalars().unique() if end.enabled
            or transports.tcp_hop(end.transport_name)]
    if not ends:
        return node.address
    if len(ends) != 1:
        return None
    try:
        far = await relay.peer_of(session, ends[0])
        relay._check_pair(ends[0], far)
    except DomainError:
        return None
    return far.node.address


async def _rows(
    session: AsyncSession, node: Node, *, settings: Settings, want_tunnels: bool
) -> list[_Row]:
    listed = await session.execute(
        select(NodeTransport)
        .where(NodeTransport.node_id == node.id)
        .where(NodeTransport.enabled.is_(True))
        .where(NodeTransport.purpose == TransportPurpose.USERS)
        .order_by(NodeTransport.config_name)
    )
    installed = discover()
    expected_exit = await _expected_exit(session, node) if want_tunnels else None
    rows: list[_Row] = []
    for row in listed.scalars().unique():
        meta = installed.get(row.transport_name)
        port_text = placement.port_of(row.params or {})
        port = int(port_text) if port_text is not None and port_text.isdigit() else None
        server_name = (
            meta.handshake.server_name(row.params or {})
            if meta is not None and meta.handshake is not None
            else None
        )
        row_exit = expected_exit
        if want_tunnels and (row.dedicated or row.bound_hop_id is not None):
            try:
                row_exit = (await relay.bound_peer(session, row)).node.address
            except DomainError:
                row_exit = None
        tunnel = await _tunnel_for(
            session,
            node,
            row,
            meta,
            settings=settings,
            has_prober=want_tunnels,
            has_exit=row_exit is not None,
        )
        rows.append(_Row(row.config_name, meta, port, server_name, tunnel, row_exit,
                         row.bound_hop_id))
    return rows


async def _tunnel_for(
    session: AsyncSession,
    node: Node,
    row: NodeTransport,
    meta: TransportMeta | None,
    *,
    settings: Settings,
    has_prober: bool,
    has_exit: bool,
) -> TunnelRequest | Reason:
    """The tunnel to ask the prober for on one row, or the reason there is none (HW-27)."""
    if meta is None:
        return Reason.TRANSPORT_NOT_INSTALLED
    if not has_prober:
        return Reason.NO_PROBER
    if not settings.probe_fetch_url:
        return Reason.NO_FETCH_URL
    if not has_exit:
        return Reason.NO_EXPECTED_EXIT
    credential = await probe_credentials.find(session, row.id)
    if credential is None or credential.placed_at is None:
        return Reason.NOT_PLACED
    try:
        # Whichever shape the transport declares it serialises into, read from the
        # declaration. The preference for the URI form is only an order of two shapes
        # nothing here interprets.
        transport = profile(row.transport_name).profile
        view = nodes.node_view(node)
        params = nodes.render_params(row)
        edge_credential = probe_credentials.rendered_for(credential, row)
        if edge_credential is None:
            return Reason.NOT_PLACED
        if SubscriptionFormat.V1_URI_LIST in meta.subscription_formats:
            shape = SubscriptionFormat.V1_URI_LIST
            content = transport.render_client(view, params, edge_credential).entry
        elif SubscriptionFormat.CLIENT_CONFIG_FILE in meta.subscription_formats:
            shape = SubscriptionFormat.CLIENT_CONFIG_FILE
            content = transport.render_client_config(view, params, edge_credential).content
        else:
            return Reason.NOT_RENDERABLE
    except Exception:
        return Reason.NOT_RENDERABLE
    return TunnelRequest(format=shape.value, content=content, fetch_url=settings.probe_fetch_url)


async def _same_host(exit_address: str, record_address: str) -> bool | None:
    """Whether the address the fetch left from is the record's. ``None``: cannot tell.

    The record's address may be a hostname, so a name is resolved; an unresolvable one is
    "cannot tell", not "different".
    """
    try:
        wanted = {ipaddress.ip_address(record_address)}
    except ValueError:
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(record_address, None)
        except OSError:
            return None
        wanted = {ipaddress.ip_address(info[4][0]) for info in infos}
    try:
        return ipaddress.ip_address(exit_address) in wanted
    except ValueError:
        return None


async def _plain_and_inside(
    node: Node,
    row: _Row,
    tunnel_lock: asyncio.Lock,
    *,
    settings: Settings,
    prober: Prober | None,
    expected_exit: str | None,
) -> list[CheckResult]:
    results: list[CheckResult] = []

    def add(check, level, outcome, reason):
        results.append(_result(node, check, level, outcome, reason, row.config_name))

    timeout = settings.health_connect_timeout
    meta = row.meta
    if meta is None:
        add(Check.PORT, Level.PLAIN, Outcome.UNKNOWN, Reason.TRANSPORT_NOT_INSTALLED)
    elif row.port is None:
        add(Check.PORT, Level.PLAIN, Outcome.UNKNOWN, Reason.NO_PORT_ON_RECORD)
    elif Layer4.TCP not in meta.listens_on:
        add(Check.PORT, Level.PLAIN, Outcome.UNKNOWN, Reason.NOT_A_TCP_PORT)
    else:
        accepted = await reach.tcp_accepts(node.address, row.port, timeout=timeout)
        add(
            Check.PORT,
            Level.PLAIN,
            Outcome.PASS if accepted else Outcome.FAIL,
            Reason.OK if accepted else Reason.NO_ANSWER,
        )
        if meta.handshake is not None:
            if not accepted:
                add(Check.HANDSHAKE, Level.PLAIN, Outcome.UNKNOWN, Reason.NOT_ANSWERING)
            elif row.server_name is None:
                add(Check.HANDSHAKE, Level.PLAIN, Outcome.UNKNOWN, Reason.NO_HANDSHAKE_NAME)
            else:
                shook = await reach.tls_handshake_completes(
                    node.address, row.port, server_name=row.server_name, timeout=timeout
                )
                add(
                    Check.HANDSHAKE,
                    Level.PLAIN,
                    Outcome.PASS if shook else Outcome.FAIL,
                    Reason.OK if shook else Reason.NO_HANDSHAKE,
                )

    if isinstance(row.tunnel, Reason):
        add(Check.TUNNEL, Level.INSIDE, Outcome.UNKNOWN, row.tunnel)
        return results
    assert prober is not None and expected_exit is not None  # a request implies both
    # One tunnel at a time, so a request's timeout covers its own tunnel and not the time it
    # spent waiting behind this node's others (see ``deploy/prober/prober.py``).
    async with tunnel_lock:
        answer = await prober.tunnel(row.tunnel)
    if answer is None:
        add(Check.TUNNEL, Level.INSIDE, Outcome.UNKNOWN, Reason.PROBER_UNAVAILABLE)
    elif not answer.fetched:
        add(Check.TUNNEL, Level.INSIDE, Outcome.FAIL, Reason.FETCH_FAILED)
    elif answer.exit_address is None:
        add(Check.TUNNEL, Level.INSIDE, Outcome.UNKNOWN, Reason.EXIT_UNKNOWN)
    else:
        same = await _same_host(answer.exit_address, expected_exit)
        if same is None:
            add(Check.TUNNEL, Level.INSIDE, Outcome.UNKNOWN, Reason.EXIT_UNKNOWN)
        elif same:
            add(Check.TUNNEL, Level.INSIDE, Outcome.PASS, Reason.OK)
        else:
            add(Check.TUNNEL, Level.INSIDE, Outcome.FAIL, Reason.WRONG_EXIT)
    return results


# --- SSH and the hop -----------------------------------------------------------------


def judge_hop(
    reading: HopReading,
    *,
    previous: HopReading | None,
    now: datetime.datetime,
    max_handshake_age: float,
) -> tuple[Outcome, Reason]:
    """Whether a hop reading is a live hop (HW-6). Pure.

    A hop is dead when no handshake was ever made, when the newest is older than the
    configured age, or when the byte counters have not moved since the previous reading.
    A counter that went DOWN is not "still": the interface was recreated, and the
    handshake test above already decided whether the new one is alive. With no previous
    reading only the handshake is judged: one reading cannot say whether bytes move.
    """
    if reading.latest_handshake is None:
        return Outcome.FAIL, Reason.HOP_NEVER_SHOOK_HANDS
    if now.timestamp() - reading.latest_handshake > max_handshake_age:
        return Outcome.FAIL, Reason.HOP_HANDSHAKE_STALE
    if previous is not None:
        before = previous.received_bytes + previous.sent_bytes
        after = reading.received_bytes + reading.sent_bytes
        if after == before:
            return Outcome.FAIL, Reason.HOP_BYTES_STILL
    return Outcome.PASS, Reason.OK


async def _ssh_and_hop(
    node: Node,
    *,
    settings: Settings,
    hop_name: str | None,
    hop_meta: TransportMeta | None,
    previous_hop: HopReading | None,
    now: datetime.datetime,
) -> tuple[list[CheckResult], HopReading | None]:
    results: list[CheckResult] = []
    plain, inside = Level.PLAIN, Level.INSIDE

    def hop_unknown(reason: Reason) -> None:
        results.append(_result(node, Check.HOP, inside, Outcome.UNKNOWN, reason, hop_name))

    try:
        target = apply.target_for(node, settings)
    except DomainError:
        results.append(
            _result(node, Check.SSH, plain, Outcome.FAIL, Reason.SSH_NOT_CONFIGURED)
        )
        if hop_name is not None:
            hop_unknown(Reason.SSH_UNREACHABLE)
        return results, None

    reading: HopReading | None = None
    try:
        async with NodeConnection(target) as connection:
            results.append(_result(node, Check.SSH, plain, Outcome.PASS, Reason.OK))
            if hop_name is None:
                return results, None
            if hop_meta is None or hop_meta.hop_question is None:
                hop_unknown(Reason.HOP_NOT_DECLARED)
                return results, None
            reading = await reach.read_hop(
                connection, name=hop_name, question=hop_meta.hop_question
            )
    except NodeUnreachable:
        # Whether SSH itself failed or the session dropped mid-reading, the node could not
        # be asked: if the SSH result was already recorded as a pass, it stands and the
        # hop reading is the unknown one.
        if not any(r.check is Check.SSH for r in results):
            results.append(_result(node, Check.SSH, plain, Outcome.FAIL, Reason.SSH_UNREACHABLE))
        if hop_name is not None:
            hop_unknown(Reason.SSH_UNREACHABLE)
        return results, None

    if reading is None:
        hop_unknown(Reason.HOP_UNREADABLE)
        return results, None
    outcome, reason = judge_hop(
        reading,
        previous=previous_hop,
        now=now,
        max_handshake_age=settings.health_hop_max_handshake_age,
    )
    results.append(_result(node, Check.HOP, inside, outcome, reason, hop_name))
    return results, reading


# --- one pass ------------------------------------------------------------------------


async def run_node_checks(
    session: AsyncSession,
    node: Node,
    *,
    settings: Settings,
    prober: Prober | None,
    now: datetime.datetime,
    previous_hop: HopReading | None = None,
) -> NodeReport | None:
    """Every check, once, against one node. ``None`` for a node the watch does not dial.

    ``previous_hop`` is the reading the last pass returned in ``NodeReport.hop`` (the
    caller that persists state keeps it); without it the hop is judged on its handshake
    alone.
    """
    if node.state not in WATCHED:
        return None

    rows = await _rows(session, node, settings=settings, want_tunnels=prober is not None)

    ends = [end for end in await relay.hop_ends(session, node.id)
            if end.purpose == TransportPurpose.RELAY_ENTRY]
    measured_by_listener = [end for end in ends
                            if end.dedicated or transports.tcp_hop(end.transport_name)]
    shared = next((end for end in ends if not end.dedicated), None)
    awg = shared if shared and shared.enabled and shared not in measured_by_listener else None
    hop_name = awg.config_name if awg else None
    hop_meta = discover().get(awg.transport_name) if awg else None

    tunnel_lock = asyncio.Lock()
    gathered = await asyncio.gather(
        _ssh_and_hop(
            node,
            settings=settings,
            hop_name=hop_name,
            hop_meta=hop_meta,
            previous_hop=previous_hop,
            now=now,
        ),
        *(
            _plain_and_inside(
                node,
                row,
                tunnel_lock,
                settings=settings,
                prober=prober,
                expected_exit=row.expected_exit,
            )
            for row in rows
        ),
    )
    (ssh_results, hop), *per_row = gathered
    results = [r for group in per_row for r in group] + ssh_results
    # A tunnel reading belongs to the hop selected by that specific listener.
    readings_by_hop = {}
    priority = {Outcome.UNKNOWN: 0, Outcome.PASS: 1, Outcome.FAIL: 2}
    for row, group in zip(rows, per_row, strict=True):
        binding = row.bound_hop_id or (shared.id if shared else None)
        for reading in group:
            if reading.check != Check.TUNNEL:
                continue
            previous = readings_by_hop.get(binding)
            if previous is None or priority[reading.outcome] > priority[previous.outcome]:
                readings_by_hop[binding] = reading
    for end in measured_by_listener:
        reading = readings_by_hop.get(end.id)
        results.append(_result(node, Check.HOP, Level.INSIDE,
                               reading.outcome if reading else Outcome.UNKNOWN,
                               reading.reason if reading else Reason.HOP_UNREADABLE,
                               end.config_name))
    return NodeReport(node_id=node.id, at=now, results=tuple(results), hop=hop)


async def run_fleet_checks(
    session: AsyncSession,
    *,
    settings: Settings,
    prober: Prober | None,
    now: datetime.datetime,
    previous_hops: dict[str, HopReading] | None = None,
) -> list[NodeReport]:
    """One pass over every watched node (HW-10), nodes checked one after another."""
    listed = await session.execute(
        select(Node).where(Node.state.in_(WATCHED)).order_by(Node.created_at, Node.id)
    )
    watched = list(listed.scalars().unique())
    previous = previous_hops or {}
    reports: list[NodeReport | None] = []
    # Sequential across nodes on purpose: the session is shared and every node's reads
    # happen before its network calls, so interleaving buys nothing but a race. The
    # network calls within one node do run together.
    for node in watched:
        reports.append(
            await run_node_checks(
                session,
                node,
                settings=settings,
                prober=prober,
                now=now,
                previous_hop=previous.get(node.id),
            )
        )
    return [r for r in reports if r is not None]


def failing_checks(reports: Sequence[NodeReport]) -> list[CheckResult]:
    """Every failing result across reports, for a caller that wants only the bad news."""
    return [result for report in reports for result in report.failing()]
