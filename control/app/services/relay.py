"""Entry→leaf hops between two nodes — backlog item 16.

WHAT: establishing, re-pointing and tearing down the tunnel that carries traffic from
      the entry node the users dial to the leaf node their traffic leaves from.
WHY:  this is the charter's topology, and it is what makes criterion 2 ("replace any
      node in ten minutes") true of a LEAF: users only ever hold the entry's address,
      so a blocked leaf is replaced by re-pointing one hop and pushing two nodes — with
      nobody touching their device.
HOW:  a hop is two ordinary ``NodeTransport`` rows that point at each other, marked
      with the end of the hop they are. Reusing the user-facing row shape rather than
      inventing a parallel table is deliberate: key minting, encryption at rest,
      rotation, apply and drift detection then work on a hop for free, and none of them
      needed a line of "if this is a relay".

      What this module refuses to do is as important as what it does. A hop row is
      never granted to a user and never appears in a subscription (see
      ``nodes.serving_transports``), because a user holding the entry↔leaf tunnel
      would be routed straight past the entry node the topology exists to hide behind.
"""

import ipaddress
import json
import logging
from collections.abc import Iterable
from typing import NamedTuple
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import String, select, tuple_, type_coerce
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from control.app.errors import (
    DomainError,
    HopEndRefused,
    NoExitThroughTheHop,
    NotFound,
)
from control.app.models import AuditAction, Node, NodeState, NodeTransport, TransportPurpose
from control.app.services import audit, keymaterial, nodes, placement, transports
from control.app.settings import bound_settings
from edge import relay as edge_relay
from edge.egress import EgressNotRenderable, TcpHopExit
from edge.registry import ConfigFormat, KeyScope, TransportMeta, discover, profile
from edge.tcp_hop import render_tcp_hop, valid_machine_id

logger = logging.getLogger(__name__)


async def hop_ends(session: AsyncSession, node_id: str) -> list[NodeTransport]:
    """Every hop end configured on one node."""
    result = await session.execute(
        select(NodeTransport)
        .where(NodeTransport.node_id == node_id)
        .where(NodeTransport.purpose.in_(TransportPurpose.relays()))
        .order_by(NodeTransport.transport_name)
    )
    return list(result.scalars().unique())


async def peer_of(session: AsyncSession, end: NodeTransport) -> NodeTransport:
    """The far end of a hop, or a loud failure.

    Loud because the alternative is rendering one end of a tunnel as though it were a
    server with no peers: a valid file, a daemon that starts, and an exit that carries
    nothing. ``peer_node_transport_id`` is SET NULL on delete precisely so this case is
    reachable and has to be handled here rather than assumed away.
    """
    if end.peer_node_transport_id is None:
        raise DomainError(
            f"the far end of this hop on node {end.node_id} is gone, so it cannot be "
            "rendered. Re-establish the hop, or remove this end."
        )
    peer = await session.get(NodeTransport, end.peer_node_transport_id)
    if peer is None:
        raise DomainError("the far end of this hop no longer exists")
    return peer


def paired(end, peer) -> bool:
    """Check reciprocal binding on full records or just the projected topology columns."""
    return (
        peer.peer_node_transport_id == end.id and end.peer_node_transport_id == peer.id
        and peer.node_id != end.node_id and peer.purpose != end.purpose
        and peer.purpose in TransportPurpose.relays() and end.purpose in TransportPurpose.relays()
        and peer.transport_name == end.transport_name and peer.dedicated == end.dedicated
    )


def _check_pair(end: NodeTransport, peer: NodeTransport) -> None:
    if not paired(end, peer) or peer.hop_machine_id != end.hop_machine_id:
        raise DomainError("the hop ends disagree about their binding")


async def _bound_entry(session: AsyncSession, row: NodeTransport) -> NodeTransport:
    end = await session.get(NodeTransport, row.bound_hop_id) if row.bound_hop_id else None
    if (not row.dedicated or row.purpose != TransportPurpose.USERS
            or end is None or not end.dedicated
            or end.node_id != row.node_id or end.purpose != TransportPurpose.RELAY_ENTRY):
        raise DomainError("the dedicated entry row has an invalid hop binding")
    return end


async def bound_peer(session: AsyncSession, row: NodeTransport) -> NodeTransport:
    end = await _bound_entry(session, row)
    peer = await peer_of(session, end)
    _check_pair(end, peer)
    return peer


class EligibleExit(NamedTuple):
    name: str
    location_label: str
    owner_user_id: str | None


async def eligible_exits(
    session: AsyncSession, *, require_serving: bool, include_disabled: bool = False,
):
    """Project validated dedicated bindings for both scope checks and route labels."""
    from control.app.services.apply import cannot_serve_again  # noqa: PLC0415

    applicable = [state for state in NodeState if not cannot_serve_again(state)]
    entry = aliased(Node)
    near, far = aliased(NodeTransport), aliased(NodeTransport)
    installed = discover()
    tcp = [name for name in installed if transports.tcp_hop(name)]
    tunnels = [name for name, meta in installed.items() if meta.hop_expressible and name not in tcp]
    candidates = (
        select(NodeTransport.id.label("listener_id"), Node.id.label("exit_id"),
               Node.name, Node.location_label, Node.owner_user_id)
        .select_from(NodeTransport)
        .join(near, near.id == NodeTransport.bound_hop_id)
        .join(far, far.id == near.peer_node_transport_id)
        .join(Node, Node.id == far.node_id)
        .join(entry, entry.id == near.node_id)
        .where(
            Node.state.in_(NodeState.serving() if require_serving else applicable),
            entry.state.in_(applicable),
            NodeTransport.dedicated.is_(True),
            True if include_disabled else NodeTransport.enabled.is_(True),
            NodeTransport.purpose == TransportPurpose.USERS,
            near.node_id == NodeTransport.node_id, near.purpose == TransportPurpose.RELAY_ENTRY,
            far.node_id != near.node_id, far.purpose == TransportPurpose.RELAY_LEAF,
            far.peer_node_transport_id == near.id, far.transport_name == near.transport_name,
            near.dedicated.is_(True), far.dedicated.is_(True),
            near.enabled.is_(True), far.enabled.is_(True),
        )
    )

    # Randomized encryption makes SQL equality meaningless. Validate the decrypted
    # pair once, then require those exact stored ciphertexts in the consuming query.
    # A concurrent change to either identity must invalidate the earlier decision.
    near_token = type_coerce(near.hop_machine_id, String)
    far_token = type_coerce(far.hop_machine_id, String)
    identities = await session.execute(
        candidates.with_only_columns(
            near.id, far.id, near_token.label("near_token"), far_token.label("far_token"),
            near.hop_machine_id, far.hop_machine_id,
        ).where(near.transport_name.in_(tcp))
    )
    verified = [
        (entry_id, leaf_id, entry_token, leaf_token)
        for entry_id, leaf_id, entry_token, leaf_token, left, right in identities
        if left == right and valid_machine_id(left)
    ]
    legacy = (
        near.transport_name.in_(tunnels)
        & near.hop_machine_id.is_(None) & far.hop_machine_id.is_(None)
    )
    matched = tuple_(near.id, far.id, near_token, far_token).in_(verified)
    return candidates.where(legacy | (near.transport_name.in_(tcp) & matched))


async def eligible_far_node(
    session: AsyncSession, row: NodeTransport, *, require_serving: bool = False,
) -> EligibleExit | None:
    """Only a live reciprocal binding supplies ownership. NULL ownership then means public."""
    exits = (await eligible_exits(session, require_serving=require_serving)).subquery()
    result = await session.execute(
        select(exits.c.name, exits.c.location_label, exits.c.owner_user_id)
        .where(exits.c.listener_id == row.id)
    )
    exit_row = result.one_or_none()
    return EligibleExit(*exit_row) if exit_row is not None else None


async def bound_owner(session: AsyncSession, row: NodeTransport) -> str | None:
    peer = await bound_peer(session, row)
    result = await session.execute(select(Node.owner_user_id).where(Node.id == peer.node_id))
    owner = result.one_or_none()
    if owner is None:
        raise DomainError("the dedicated entry hop has no far node")
    return owner.owner_user_id


async def exit_through_hop(
    session: AsyncSession, node: Node, row: NodeTransport | None = None
) -> TcpHopExit | str | None:
    """The tunnel source for a listener, or the ordinary shared source when row is omitted.

    ``None`` for a node with no hop of its own: a leaf, or a single-box deployment. That
    is every node that has always exited directly and must keep doing so, which is why
    this is the answer a node gets when the query finds nothing rather than an error.

    Read from the row's EXISTENCE and not from ``enabled``, and the difference is decision
    3. A hop end an operator has switched off is a tunnel that is not running — so the
    user-facing config still points at an address that is not there, and the user gets
    no exit. Filtering on ``enabled`` would instead hand that node back its direct
    outbound: a user in Russia exiting in Russia the moment somebody unticks a box.
    """
    if row is not None and row.node_id != node.id:
        raise DomainError("the listener belongs to a different entry")
    if row is not None and (row.dedicated or row.bound_hop_id is not None):
        end = await _bound_entry(session, row)
        if transports.tcp_hop(end.transport_name):
            return await _tcp_exit(session, end)
        _check_pair(end, await peer_of(session, end))
        return edge_relay.exit_via(hop_view(end))
    result = await session.execute(
        select(NodeTransport)
        .where(NodeTransport.node_id == node.id)
        .where(NodeTransport.purpose == TransportPurpose.RELAY_ENTRY)
        .where(NodeTransport.dedicated.is_(False))
        .order_by(NodeTransport.transport_name)
    )
    ends = list(result.scalars().unique())
    if not ends:
        return None
    if len(ends) > 1:
        raise DomainError(
            f"node {node.name!r} has {len(ends)} shared exits. Select one shared hop "
            "before applying it."
        )
    if transports.tcp_hop(ends[0].transport_name):
        return await _tcp_exit(session, ends[0])
    return edge_relay.exit_via(
        edge_relay.HopEnd(node=nodes.node_view(node), params=nodes.render_params(ends[0]))
    )


async def tcp_entry_config(session: AsyncSession, end: NodeTransport) -> str:
    """An unavailable pair still gives the entry an explicit, closed default outbound."""
    try:
        peer = await peer_of(session, end)
        if end.enabled and peer.enabled:
            return render_end(end, peer)
    except DomainError:
        pass
    return json.dumps({"log": {"loglevel": "none"}, "outbounds": [{"protocol": "blackhole"}]})


def accepts_tcp_exit(meta: TransportMeta) -> bool:
    return meta.serves_users_through_a_hop and meta.config_format == ConfigFormat.XRAY_JSON


async def _tcp_exit(session: AsyncSession, end: NodeTransport) -> TcpHopExit:
    config = await tcp_entry_config(session, end)
    return TcpHopExit(json.loads(config)["outbounds"][0])


async def dials_a_hop(session: AsyncSession, node_id: str) -> bool:
    """Whether this node's own way out is a hop — M25.

    ``exit_through_hop``'s question without its answer, and deliberately not that
    function: this is asked at a DOOR, before anything is minted, where the address is
    not wanted and the work of getting it is a liability. That one renders the end's
    parameters, which decrypts this node's stored material, and refuses out loud when a
    node holds two entry ends — both right where it is called from (an apply, which needs
    the address and must not proceed on a node with two ways out) and both wrong here,
    where the caller only needs to know whether there is one.

    Read from the row's EXISTENCE and not from ``enabled``, which is the same decision
    ``exit_through_hop`` documents: a hop end switched off is a hop that is down, not a
    node that has got its direct exit back. A door that consulted the flag would let the
    combination in through a switched-off hop and find it again the moment the operator
    switched the hop back on — at the apply, which is where this refusal exists to stop
    the operator ending up.

    The LEAF end of a hop is not a way out and is not counted: that node's users leave
    by its own route, which is route B and is untouched by any of this.
    """
    result = await session.execute(
        select(NodeTransport.id)
        .where(NodeTransport.node_id == node_id)
        .where(NodeTransport.purpose == TransportPurpose.RELAY_ENTRY)
        .where(NodeTransport.dedicated.is_(False))
        .limit(1)
    )
    return result.first() is not None


async def has_routing_hop(session: AsyncSession, node_id: str) -> bool:
    """Direct sites can apply to a bound listener even without a shared exit."""
    if await dials_a_hop(session, node_id):
        return True
    splitters = [name for name, meta in discover().items() if meta.splits_by_destination]
    exits = await eligible_exits(session, require_serving=False)
    return await session.scalar(exits.where(
        NodeTransport.node_id == node_id, NodeTransport.transport_name.in_(splitters)
    ).limit(1)) is not None


def hop_view(node_transport: NodeTransport) -> edge_relay.HopEnd:
    """Project one stored end into the pure value object ``edge.relay`` renders from."""
    return edge_relay.HopEnd(
        node=nodes.node_view(node_transport.node),
        params=nodes.render_params(node_transport),
    )


async def routes_for_entry(session: AsyncSession, node: Node) -> dict[str, edge_relay.HopRoute]:
    ends = [end for end in await hop_ends(session, node.id)
            if end.purpose == TransportPurpose.RELAY_ENTRY]
    return _awg_routes([end for end in ends if not transports.tcp_hop(end.transport_name)])


def _awg_routes(ends: list[NodeTransport]) -> dict[str, edge_relay.HopRoute]:
    shared = [end.id for end in ends if not end.dedicated]
    if len(shared) > 1:
        raise DomainError("the entry has more than one shared exit")
    try:
        return edge_relay.hop_routes(
            {end.id: hop_view(end) for end in ends}, shared=next(iter(shared), None)
        )
    except (edge_relay.HopNotRenderable, KeyError, ValueError):
        raise DomainError("the entry has invalid or conflicting hop routes") from None


def render_end(end: NodeTransport, peer: NodeTransport, *, route_table: int | None = None) -> str:
    """This end's configuration for the hop it belongs to.

    Both ends are rendered together — a hop is only expressible as a pair — and the one
    belonging to ``end`` is returned. That is what makes the entry/leaf asymmetry
    (only the entry dials) come out of ``edge.relay`` rather than being reconstructed
    here from the purpose column.
    """
    _check_pair(end, peer)
    leaf = peer if end.purpose == TransportPurpose.RELAY_ENTRY else end
    if not end.dedicated and leaf.node.owner_user_id is not None:
        raise DomainError(nodes.PRIVATE_NODE_IS_NO_EXIT.format(name=leaf.node.name))
    if transports.tcp_hop(end.transport_name):
        entry = end if leaf is peer else peer
        pair = _render_tcp_pair(profile(end.transport_name), hop_view(entry), hop_view(leaf),
                                end.hop_machine_id)
        return pair[0 if end is entry else 1]
    if end.dedicated and end.purpose == TransportPurpose.RELAY_ENTRY and route_table is None:
        raise DomainError("the dedicated hop needs its own route table")
    near, far = hop_view(end), hop_view(peer)
    if end.purpose == TransportPurpose.RELAY_ENTRY:
        entry_config, _ = edge_relay.render_hop(
            end.transport_name, entry=near, leaf=far,
            **({"route_table": route_table} if route_table is not None else {}),
        )
        return entry_config
    _, leaf_config = edge_relay.render_hop(end.transport_name, entry=far, leaf=near)
    return leaf_config


# What an operator is told when two ends would render into files that carry nothing.
# One sentence, used where a hop is first established and where one end of an existing
# hop is rewritten, because those are the same mistake at two moments — and because
# ``HopNotRenderable`` is not a ``DomainError``: whichever path lets it escape answers
# 500 and tells the operator that nothing was changed.
HOP_WOULD_NOT_WORK = "these two ends would not form a working tunnel: {reason}"


def check_renders_as_a_pair(
    end: NodeTransport, peer: NodeTransport, *, end_params: dict, peer_params: dict,
    peer_node: Node | None = None,
) -> None:
    """Refuse two hop ends that would not carry traffic — before either one is written.

    ``render_end`` renders what the rows CURRENTLY hold; this renders what a caller is
    about to write into them, which is the difference that matters to anything rewriting
    one end of a live hop. ``edge.relay`` refuses the combinations that produce two
    individually valid configuration files and a handshake that never completes —
    mismatched symmetric material above all — and it does so by raising
    ``HopNotRenderable``, which is not a ``DomainError``. A caller that renders after it
    has committed therefore does not get a refusal at all: it gets a 500 over a change
    that has already happened.

    Pure: it reads the two rows' nodes and renders. Nothing is written and nothing is
    read from the database, so it is safe to call between validating and committing —
    which is the only place it belongs.
    """
    near = edge_relay.HopEnd(node=nodes.node_view(end.node), params=end_params)
    # Render a proposed destination without reparenting a persisted row for a preview.
    far = edge_relay.HopEnd(node=nodes.node_view(peer_node or peer.node), params=peer_params)
    entry, leaf = (
        (near, far) if end.purpose == TransportPurpose.RELAY_ENTRY else (far, near)
    )
    if transports.tcp_hop(end.transport_name):
        _check_pair(end, peer)
        _render_tcp_pair(profile(end.transport_name), entry, leaf, end.hop_machine_id)
        return
    try:
        edge_relay.render_hop(end.transport_name, entry=entry, leaf=leaf)
    except edge_relay.HopNotRenderable as exc:
        raise DomainError(HOP_WOULD_NOT_WORK.format(reason=exc)) from exc


def _end_word(purpose: TransportPurpose) -> str:
    """Which end of the hop this is, in the word an operator uses for it.

    ``relay-entry`` is the column's vocabulary and belongs in the database, not in a
    sentence somebody reads while a rotation is half done. A two-way branch on our own
    topology enum, in the module that owns hops — it names no protocol and there is no
    third end.
    """
    return "entry" if purpose == TransportPurpose.RELAY_ENTRY else "leaf"


def _plainly(message: str) -> str:
    """A Pydantic message as the sentence the transport actually wrote.

    Pydantic prefixes a custom validator's own text with ``Value error,`` — so the
    transport's carefully written *"is not a private address — a public range here
    would route the node's own traffic into the tunnel"* reaches the operator wearing a
    label about Pydantic's internals. The prefix is dropped and nothing else is
    rewritten: a transport's own words are the best sentence available here, and every
    other message shape (``Input should be a valid integer``) is already plain.
    """
    for noise in ("Value error, ", "Assertion failed, "):
        if message.startswith(noise):
            return message[len(noise):]
    return message


# What stands in a refusal where a held value was struck out. A marker rather than an
# ellipsis, because an operator reading *"does not match the key [withheld]"* can tell
# that this panel removed something — a sentence that simply stopped short would read as
# the transport's own words and send them looking for a value that was never there.
WITHHELD = "[withheld]"

# The longest value a refusal may repeat back, and what stands in its place when it is
# longer. Not a rule about what a transport may be GIVEN — its own model decides that —
# but about what this control plane PRINTS: a validator quotes the value it rejected, so
# a thousand characters pasted into an address box came back as a thousand characters of
# the operator's own paste in a dialog, pushing every control below it off the screen.
# Found in M16's acceptance on the resolver box and again in M17's on an address box, so
# it is closed once, here, where every refusal about a parameter is already composed —
# which also closes the API envelope, where the same thousand characters were echoed.
#
# 128 is generous against real input: the longest value any shipped transport legitimately
# takes is a hostname, and an address with its prefix is under twenty. Nothing a working
# submission produces comes near it.
#
# A named marker rather than an ellipsis, for ``WITHHELD``'s own reason: a sentence that
# simply stopped short reads as the transport's own words, and the operator goes looking
# for a value that was never there.
TOO_LONG_TO_REPEAT = 128
OVER_LONG = "[too long to repeat]"


def refused_fields(
    exc: ValidationError, *, withholding: Iterable[object]
) -> dict[str, str]:
    """A transport's refusal as ``{parameter: sentence}``, carrying no held value.

    THE ONE PLACE that decides what may not be printed. Every path in this codebase that
    validates operator parameters against a transport's own model composes its refusal
    here, and the list is written out rather than described so that the next path added
    can see whether it is on it:

    * ``nodes.enable_transport`` — first enabling a transport on a node;
    * ``relay.establish_hop`` — both ends of a hop, below;
    * ``rotation.rotate_keys`` — re-minting a node's material;
    * ``rotation.replace_params`` — replacing an operator-supplied parameter.

    All four validate a mapping into which freshly minted or stored secrets have just
    been merged. It was four separate implementations, each answering "what may not be
    printed" differently at its own caller, which is how one of them stopped being
    updated: the console's allow-list closed the class of LOCATIONS and left the class
    of MESSAGES open. A ``field_validator`` on a field the form legitimately has a box
    for reads the rest of the already-validated mapping through ``info.data``, so
    Pydantic files the complaint at a real box name and the sentence — carrying the
    node's decrypted private key — is printed as visible text. See
    ``docs/decisions.md`` (2026-09-10).

    TWO THINGS THAT VALIDATE AND ARE DELIBERATELY NOT HERE, so that "every path" above
    means what it says. The add-node form (``panel/routes.py``) validates a schema that
    carries an SSH private key, but composes its own sentence from the error's TYPE and
    never reads ``msg`` at all — it cannot print a validator's words, so there is
    nothing here to strike. And ``apply.validate_before_push`` puts an external
    checker's output about a RENDERED config into a failure message; that is not a
    ``ValidationError`` and not a mapping of fields, and closing it is a different guard
    on a different value — it is not covered by this function and must not be assumed to
    be.

    So the values are removed here, while they are still in scope, rather than sorted
    four surfaces later: this closes ``fields``, the flattened message, the console and
    the API envelope at once — and the pre-redesign page's outcome fragment, which was
    the fourth until M9.6 deleted it. The console's allow-list stays as the second line
    of defence.

    ``withholding`` is **what is stored encrypted or minted as secret** — the same set
    ``stored_material`` sweeps for in the tests — and deliberately not "everything
    minted". A value the transport declared not-secret ships inside every user's own
    link, so striking it out of a sentence protects nothing and costs the operator a
    reason; some of those are also short enough that a blanket substring strike would
    eat unrelated text. There is no minimum length on a value that IS secret, and that
    asymmetry is the point: over-redaction costs a word, under-redaction prints a key.

    Matching is exact substring, longest value first so that a value containing another
    is struck whole.

    WHAT THIS CANNOT SEE, which is the residual after it and the accurate record of it:
    a value the validator TRANSFORMED before quoting — re-encoded (base64 to hex),
    truncated to a prefix, case-folded, or reversed — is not the same substring and
    survives. Nothing downstream covers that either; the console's allow-list is about
    where a complaint is filed, not what it says. A transport whose validator quotes a
    derivative of what it was given is the shape this guard would miss, and the only
    real answer to it is the one the codebase already relies on everywhere else: a
    transport's validator quotes the operator's input and not the material minted
    alongside it.

    The location is redacted too — a name is normally a Python identifier and safe, but
    a nested one can carry a mapping key, and this costs one line.

    AND WHAT IS PRINTABLE IS ALSO BOUNDED IN LENGTH — see ``TOO_LONG_TO_REPEAT``. A
    validator quotes the value it rejected, so an over-long paste was echoed whole into a
    dialog and into the API envelope; it is struck out here by the same mechanism as a
    held value, with its own marker, because the reason is different.
    """
    values = sorted(
        {str(value) for value in withholding if value is not None and value != ""},
        key=len,
        reverse=True,
    )
    # What the operator themselves sent, where it is too long to put back on a screen.
    # Struck out by the same mechanism and for a different reason: not because it is
    # secret, but because a refusal that repeats it is a refusal nobody can read past.
    # Taken from Pydantic's own record of what failed, so no caller has to hand it over.
    bulky = sorted(
        {
            error["input"]
            for error in exc.errors()
            if isinstance(error.get("input"), str)
            and len(error["input"]) > TOO_LONG_TO_REPEAT
        },
        key=len,
        reverse=True,
    )
    fields: dict[str, str] = {}
    for error in exc.errors():
        where = _readable(".".join(str(part) for part in error["loc"]), values, bulky)
        fields.setdefault(where, _readable(_plainly(error["msg"]), values, bulky))
    return fields


def _readable(text: str, values: list[str], bulky: list[str]) -> str:
    """One sentence with every held value struck out and every unprintable one shortened.

    Held values first, so a value that is both secret and over-long is named as withheld
    rather than merely as long: over-redaction costs a word, under-redaction prints a key.
    """
    return _without(_without(text, values), bulky, OVER_LONG)


def _without(text: str, values: list[str], marker: str = WITHHELD) -> str:
    """One sentence with every listed value struck out of it."""
    for value in values:
        text = text.replace(value, marker)
    return text


def _endpoint_key(address: str):
    normalized = address.rstrip(".").casefold()
    try:
        return ipaddress.ip_address(normalized)
    except ValueError:
        return normalized


def _render_tcp_pair(transport, entry, leaf, machine_id) -> tuple[str, str]:
    """Validate the proposed endpoints on creation, draft edits and reapply."""
    if _endpoint_key(entry.node.address) == _endpoint_key(leaf.node.address):
        raise DomainError("TCP hop endpoints must have distinct addresses")
    if entry.params:
        raise DomainError("TCP hop settings belong to the leaf listener")
    try:
        return render_tcp_hop(transport, entry=entry.node, leaf=leaf.node,
                              leaf_params=leaf.params, machine_id=machine_id)
    except (ValueError, edge_relay.HopNotRenderable):
        raise DomainError("invalid TCP hop endpoint or leaf listener settings") from None


async def _tcp_hop_ends(session, transport, entry_node, leaf_node, entry_params, leaf_params,
                        dedicated) -> list[NodeTransport]:
    transport_name = transport.meta.name
    minted = keymaterial.mint(transport.meta.key_material, KeyScope.NODE)
    machine_id = str(uuid4())
    try:
        settings = transport.validate({**leaf_params, **minted.params, **minted.secrets})
    except ValueError:
        raise DomainError("invalid TCP hop endpoint or leaf listener settings") from None
    _render_tcp_pair(transport, edge_relay.HopEnd(nodes.node_view(entry_node), entry_params),
                     edge_relay.HopEnd(nodes.node_view(leaf_node), settings), machine_id)
    ends = []
    for node, purpose in ((entry_node, TransportPurpose.RELAY_ENTRY),
                          (leaf_node, TransportPurpose.RELAY_LEAF)):
        listening = purpose == TransportPurpose.RELAY_LEAF
        params = ({k: v for k, v in settings.items() if k not in minted.secrets}
                  if listening else {})
        config_name = await placement.claim(
            session, node=node, transport_name=transport_name, params=params,
            purpose=purpose, settings=bound_settings(),
        )
        ends.append(NodeTransport(
            node=node, node_id=node.id, transport_name=transport_name,
            config_name=config_name, params=params, purpose=purpose,
            secrets=json.dumps(minted.secrets if listening else {}),
            hop_machine_id=machine_id, dedicated=dedicated, enabled=True,
        ))
    return ends


async def prepare_hop(
    session: AsyncSession,
    *,
    dedicated: bool = False,
    template_id: str | None = None,
    listener_port: int | None = None,
    entry_node_id: str,
    leaf_node_id: str,
    transport_name: str,
    entry_params: dict,
    leaf_params: dict,
) -> tuple[NodeTransport, NodeTransport, NodeTransport | None]:
    """Configure both ends of one hop, minting each end's material.

    Validated as a PAIR before either row is written. A hop whose ends disagree is two
    perfectly valid files and a tunnel that never comes up, so half-establishing one
    would leave the operator with a node that looks configured and an exit that is
    unreachable — which is the failure mode this whole module is shaped around.
    """
    if not dedicated and (template_id is not None or listener_port is not None):
        raise DomainError("listener placement requires a dedicated hop")
    await nodes.lock_topology(session)
    await session.execute(select(Node.id).where(Node.id.in_([entry_node_id, leaf_node_id]))
                          .order_by(Node.id).with_for_update())
    installed = discover()
    if transport_name not in installed:
        raise NotFound(
            f"no transport named {transport_name!r} is installed "
            f"(have: {', '.join(sorted(installed))})"
        )

    if entry_node_id == leaf_node_id:
        raise DomainError("a node cannot be its own exit")

    entry_node = await nodes.get_node(session, entry_node_id)
    leaf_node = await nodes.get_node(session, leaf_node_id)

    # An ordinary request always selects a shared exit, even for an owned far node.
    await session.refresh(entry_node, ["owner_user_id"])
    await session.refresh(leaf_node, ["owner_user_id"], with_for_update=True)
    if not dedicated and leaf_node.owner_user_id is not None:
        raise DomainError(nodes.PRIVATE_NODE_IS_NO_EXIT.format(name=leaf_node.name))

    offers = await nodes.user_facing_on(session, entry_node.id)
    template = None
    if dedicated:
        if await session.scalar(select(NodeTransport.id).where(
            NodeTransport.node_id == leaf_node_id, NodeTransport.dedicated.is_(True),
            NodeTransport.purpose == TransportPurpose.RELAY_LEAF,
        ).limit(1)):
            raise DomainError("the private node already has a dedicated hop")
        if leaf_node.owner_user_id is None or entry_node.owner_user_id is not None:
            raise DomainError("a dedicated hop needs a public entry and a private far node")
        templates = [
            row for row in offers
            if row.enabled and row.bound_hop_id is None
            and (template_id is None or row.id == template_id)
            and row.transport_name in installed
            and installed[row.transport_name].serves_users_through_a_hop
        ]
        if len(templates) != 1:
            raise DomainError("select one enabled entry listener as the dedicated route template")
        template = templates[0]
    elif await dials_a_hop(session, entry_node.id):
        raise DomainError("the entry already has a shared exit")

    # THE SECOND DOOR — M25, and the same rule as ``nodes._enable``'s approached from the
    # other side. Giving a node a hop is giving its users ``Egress.HOP``, so every
    # transport it already offers them has to be one that can honour it; a kernel tunnel
    # cannot, and the node's next apply would refuse to render the row it has been serving
    # from. Refused here rather than there, before either end is minted or written, so the
    # operator's fleet is exactly as it was and no material exists to be thrown away.
    #
    # Only the ENTRY node is asked. The leaf's users exit by the leaf's own route
    # exactly as they always have — that is route B, and nine field walks are built on it.
    #
    # Every user-facing row on it, switched on or not, for ``dials_a_hop``'s reason: a
    # row that is off can be switched back on from this panel, and that surface has no
    # node to refuse about. Sorted by the transport's name so a node offering two
    # unrenderable rows names the same one every time rather than whichever the database
    # returned first.
    #
    # A row naming a transport this image no longer ships is skipped, not refused: it
    # renders nothing whatever this node's topology is, so it is not this refusal's
    # subject and a sentence about the hop would send the operator after the wrong thing.
    #
    # WHICH SENTENCE is decided by the row's own ``enabled``, and only the sentence —
    # both states are refused, for the reason above. An operator who withdrew the
    # transport has been told by this panel that it is out of every user's link, so
    # answering them with "already offers" is this panel disagreeing with itself about
    # the row they are looking at; the withdrawn sentence says what is true of it and why
    # a row nobody is being served on still stands in the way (M25's second walk).
    ordinary_offers = [] if dedicated else offers
    for offer in ordinary_offers:
        offered = installed.get(offer.transport_name)
        if offered is not None and not offered.serves_users_through_a_hop:
            refusal = (
                transports.NO_HOP_OVER_WHAT_IT_OFFERS
                if offer.enabled
                else transports.NO_HOP_OVER_WHAT_IT_HOLDS
            )
            raise NoExitThroughTheHop(
                refusal.format(node=entry_node.name, name=offer.transport_name)
            )

    # What used to stand here was a refusal when either node already had a row for this
    # transport, whatever that row was FOR — so a node offering AmneziaWG to users
    # could never become a hop end over it, which is the defect M15 is about. The rule
    # moved onto what actually collides (``services.placement``) and is asked per end
    # below, once each end's parameters have been validated.

    meta = installed[transport_name]
    transport = profile(transport_name)

    if hasattr(transport.profile, "tcp_hop_settings"):
        selected = [template] if dedicated else [row for row in offers if not row.dedicated]
        if any(row.transport_name in installed
               and not accepts_tcp_exit(installed[row.transport_name]) for row in selected):
            raise NoExitThroughTheHop("this listener cannot use a TCP hop")
        ends = await _tcp_hop_ends(session, transport, entry_node, leaf_node,
                                   entry_params, leaf_params, dedicated)
        entry_end, leaf_end = ends
    else:
        entry_minted = keymaterial.mint(meta.key_material, KeyScope.NODE)
        leaf_minted = keymaterial.mint(meta.key_material, KeyScope.NODE)

        # Values the transport DECLARED as symmetric are minted once and copied, never
        # minted twice. See ``KeySpec.shared_between_peers``: nothing here recognises the
        # field by name, so a future transport with a different symmetric value works
        # unchanged.
        for spec in meta.key_material:
            if spec.scope is not KeyScope.NODE or not spec.shared_between_peers:
                continue
            for side in ("params", "secrets"):
                entry_side = getattr(entry_minted, side)
                if spec.name in entry_side:
                    getattr(leaf_minted, side)[spec.name] = entry_side[spec.name]

        # Both ends' secrets, gathered once: a refusal at either end is composed from a
        # mapping that holds one of them, and a symmetric value is the same string in both.
        withheld_values = [*entry_minted.secrets.values(), *leaf_minted.secrets.values()]

        ends = []
        for node, supplied, minted, purpose in (
            (entry_node, entry_params, entry_minted, TransportPurpose.RELAY_ENTRY),
            (leaf_node, leaf_params, leaf_minted, TransportPurpose.RELAY_LEAF),
        ):
            merged = {**supplied, **minted.params, **minted.secrets}
            try:
                validated = transport.validate(merged)
            except ValidationError as exc:
                # Kept PER FIELD as well as flattened into the sentence. A caller with a
                # form has somewhere to put "this box, this reason", and one sentence at the
                # top of a twenty-four-box form makes the operator hunt for the parameter
                # the prose names. See ``HopEndRefused``.
                #
                # Never the VALUES of the mapping: at this point it holds the private keys
                # just minted for BOTH ends, and a validator's complaint may quote what it
                # was given whichever field it names. It is not enough to assume it quotes
                # only what the operator typed — that assumption is what
                # ``refused_fields`` was written to stop relying on, so every minted secret
                # is struck out of every sentence here, before ``fields`` or the flattened
                # message reaches a caller that renders either without choosing to.
                fields = refused_fields(exc, withholding=withheld_values)
                problems = "; ".join(
                    f"{where}: {message}" for where, message in fields.items()
                )
                raise HopEndRefused(
                    f"transport {transport_name!r} rejected the {_end_word(purpose)} end's "
                    f"parameters — {problems}",
                    purpose=str(purpose),
                    fields=fields,
                ) from exc

            # This end's collisions on ITS OWN node, in the same one place the enable route
            # asks — M15. Per end rather than per hop: the two ends are on two different
            # nodes and each is placed against whatever that node already runs.
            config_name = await placement.claim(
                session,
                node=node,
                transport_name=transport_name,
                params=validated,
                settings=bound_settings(),
                # A hop end is not a user-facing row, and the delivery rule cares which:
                # a node that carries only hop ends answers nobody and serves no
                # subscription refreshes, so its ports are entirely its transports'.
                purpose=purpose,
            )

            secret_keys = set(minted.secrets)
            ends.append(
                NodeTransport(
                    node=node,
                    node_id=node.id,
                    transport_name=transport_name,
                    config_name=config_name,
                    params={k: v for k, v in validated.items() if k not in secret_keys},
                    secrets=json.dumps(
                        {k: v for k, v in validated.items() if k in secret_keys}
                    ),
                    purpose=purpose,
                    dedicated=dedicated,
                    # A hop is never in a subscription, so ``enabled`` says only that the
                    # tunnel should be running.
                    enabled=True,
                )
            )

        entry_end, leaf_end = ends

        # Rendered before anything is written. ``edge.relay`` refuses the combinations that
        # would produce two valid files and no tunnel — ends on different networks, both
        # ends on one address, mismatched symmetric material — and refusing here means the
        # operator's mistake costs them a form submission rather than a dead exit.
        try:
            edge_relay.render_hop(
                transport_name,
                entry=edge_relay.HopEnd(
                    node=nodes.node_view(entry_node),
                    params={**entry_end.params, **json.loads(entry_end.secrets)},
                ),
                leaf=edge_relay.HopEnd(
                    node=nodes.node_view(leaf_node),
                    params={**leaf_end.params, **json.loads(leaf_end.secrets)},
                ),
            )
        except edge_relay.HopNotRenderable as exc:
            raise DomainError(HOP_WOULD_NOT_WORK.format(reason=exc)) from exc

    return entry_end, leaf_end, template


async def establish_hop(
    session: AsyncSession,
    *,
    dedicated: bool = False,
    template_id: str | None = None,
    listener_port: int | None = None,
    entry_node_id: str,
    leaf_node_id: str,
    transport_name: str,
    entry_params: dict,
    leaf_params: dict,
) -> tuple[NodeTransport, NodeTransport]:
    """Revalidate both ends inside the transaction that creates the pair."""
    entry_end, leaf_end, template = await prepare_hop(
        session, entry_node_id=entry_node_id, leaf_node_id=leaf_node_id,
        transport_name=transport_name, entry_params=entry_params, leaf_params=leaf_params,
        dedicated=dedicated, template_id=template_id, listener_port=listener_port,
    )
    entry_node, leaf_node = entry_end.node, leaf_end.node
    session.add_all([entry_end, leaf_end])
    await session.flush()
    entry_end.peer_node_transport_id = leaf_end.id
    leaf_end.peer_node_transport_id = entry_end.id
    if template is not None:
        from control.app.services import users  # noqa: PLC0415

        params = dict(template.params)
        if listener_port is None:
            listener_port = await placement.next_listener_port(
                session, entry_node, template, bound_settings()
            )
        params[transports.PORT_FIELD] = listener_port
        listener = await nodes._enable(
            session, node_id=entry_node.id, transport_name=template.transport_name, params=params,
        )
        if not transports.tcp_hop(entry_end.transport_name):
            # Listener admission validates the kernel routes it can bind to.
            routes = await routes_for_entry(session, entry_node)
            try:
                edge_relay.render_bound_server(listener.transport_name, nodes.node_view(entry_node),
                                              nodes.render_params(listener), hop=entry_end.id,
                                              routes=routes)
            except (ValueError, EgressNotRenderable, edge_relay.HopNotRenderable):
                raise DomainError(
                    "the entry settings cannot render this dedicated listener"
                ) from None
        listener.dedicated = True
        listener.bound_hop_id = entry_end.id
        await session.flush()
        if entry_node.state in NodeState.serving():
            for user in await users.list_users(session):
                if user.is_active:
                    await users.grant_on(session, user, [listener])
    # Which two nodes, by the names the operator gave them, in the order the tunnel
    # runs: the entry dials, the leaf waits. Neither end's parameters and neither
    # node's address — a hop's twenty-two typed values are what this table has no
    # column for, on purpose.
    audit.record(
        session,
        AuditAction.HOP_ESTABLISHED,
        first_label=entry_node.name,
        second_label=leaf_node.name,
    )
    await session.commit()

    logger.info("hop established between nodes %s and %s", entry_node.id, leaf_node.id)
    return entry_end, leaf_end


async def dissolve_hop(session: AsyncSession, *, node_transport_id: str) -> list[str]:
    """Remove both ends of a hop. Returns the node ids that need re-applying.

    Both ends, always. Removing one would leave the other configured to expect a peer
    that is no longer configured — a node still holding a tunnel interface for an exit
    that has been decommissioned.
    """
    await nodes.lock_topology(session)
    end = await session.get(NodeTransport, node_transport_id, populate_existing=True)
    if end is None:
        raise NotFound("no such transport on any node")
    if end.purpose not in TransportPurpose.relays():
        raise DomainError("that transport is not part of a hop")

    if end.dedicated and (
        end.purpose == TransportPurpose.RELAY_ENTRY or end.peer_node_transport_id is not None
    ):
        from control.app.services import apply  # noqa: PLC0415

        peer = await peer_of(session, end) if end.peer_node_transport_id is not None else None
        if peer is not None:
            _check_pair(end, peer)
        near = end if end.purpose == TransportPurpose.RELAY_ENTRY else peer
        entry_id = near.node_id
        entry = await nodes._lock_owner_assignment(session, entry_id)
        affected_nodes = [end.node_id] + ([peer.node_id] if peer is not None else [])
        near_id = near.id
        pin = entry.ssh_host_key
        while True:
            if await apply.pin_owner_delivery(session, entry):
                pin = entry.ssh_host_key
            elif (not entry.owner_delivery_pending
                  and await apply.prepare_owner_delivery(session, entry, None)):
                entry.owner_delivery_pending = True
                await session.commit()
            else:
                break
            session.expire_all()
            entry = await nodes._lock_owner_assignment(session, entry_id)
            if entry.ssh_host_key != pin:
                raise DomainError("The SSH host identity changed before removal.")
        end = await session.get(NodeTransport, node_transport_id, populate_existing=True)
        if end is None:
            return affected_nodes
        listener = await session.scalar(select(NodeTransport).where(
            NodeTransport.bound_hop_id == near_id))
        if listener is not None:
            if not listener.dedicated or listener.purpose != TransportPurpose.USERS or (
                listener.node_id != entry_id
            ):
                raise DomainError("the dedicated entry row has an invalid hop binding")
            if end.peer_node_transport_id is not None:
                await bound_peer(session, listener)
            await nodes.remember_withdrawals(session, listener)
            if entry.owner_delivery_pending:
                await apply.withdraw_route_delivery(session, entry, listener.id)
            await session.delete(listener)
            await session.flush()

        if entry.owner_delivery_pending:
            # Keep both hop IDs addressable until the committed credential withdrawal
            # has been published. A retry through either end resumes here.
            if listener is not None:
                await session.commit()
                session.expire_all()
                entry = await nodes._lock_owner_assignment(session, entry_id)
                if entry.ssh_host_key != pin:
                    raise DomainError("The SSH host identity changed before publication.")
                end = await session.get(NodeTransport, node_transport_id)
                if end is None:
                    return affected_nodes
            if entry.owner_delivery_pending:
                await apply.publish_owner_delivery(session, entry)
                entry.owner_delivery_pending = False

    affected = [end.node_id]
    # Read before anything is deleted, and off the loaded rows: both names are gone
    # from this transaction by the time the entry is written, and a label looked up
    # afterwards would be a label that cannot be read.
    # Fetched by id rather than reached through ``end.node``: an eagerly configured
    # relationship is still unloaded on a row this session created itself, and touching
    # it is lazy I/O, which an async session answers with MissingGreenlet.
    labels = [(await nodes.get_node(session, end.node_id)).name, None]
    if end.peer_node_transport_id is not None:
        peer = await session.get(NodeTransport, end.peer_node_transport_id)
        if peer is not None:
            _check_pair(end, peer)
            affected.append(peer.node_id)
            labels[1] = (await nodes.get_node(session, peer.node_id)).name
            if end.purpose == TransportPurpose.RELAY_LEAF:
                # Entry first, the way the tunnel runs and the way ``establish_hop``
                # wrote it, so the trail reads the same whichever end the operator
                # happened to tear down from.
                labels.reverse()
            # Unlinked first: with the FK still pointing at a row being deleted in the
            # same flush, the SET NULL and the delete race in an order SQLAlchemy is
            # free to choose.
            peer.peer_node_transport_id = None
            end.peer_node_transport_id = None
            await session.flush()
            await session.delete(peer)
    await session.delete(end)
    # Both ends' node names when there were two, one when the operator is removing what
    # was left of a half hop — which is exactly the case the second label being nullable
    # exists for.
    audit.record(
        session,
        AuditAction.HOP_DISSOLVED,
        first_label=labels[0],
        second_label=labels[1],
    )
    await session.commit()
    logger.info("hop dissolved from node-transport %s", node_transport_id)
    return affected


async def list_hops(session: AsyncSession) -> list[tuple[NodeTransport, NodeTransport | None]]:
    """Every hop, as (entry end, leaf end) pairs, for the panel.

    A half-hop is returned with ``None`` rather than skipped: the operator has to be
    able to SEE that one end is missing, which is the whole reason the foreign key is
    SET NULL rather than CASCADE.
    """
    result = await session.execute(
        select(NodeTransport)
        .where(NodeTransport.purpose == TransportPurpose.RELAY_ENTRY)
        .join(Node)
        .order_by(Node.name)
    )
    pairs = []
    for entry_end in result.scalars().unique():
        peer = (
            await session.get(NodeTransport, entry_end.peer_node_transport_id)
            if entry_end.peer_node_transport_id
            else None
        )
        pairs.append((entry_end, peer))
    return pairs
