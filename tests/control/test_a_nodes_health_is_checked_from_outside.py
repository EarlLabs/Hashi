"""M43.1 — one pass of the health checks, run against the node records, as data.

WHAT: ``services/health_checks`` — the plain level (port, handshake), the inside level (a
      tunnel through the prober), the hop, and SSH — and the probe's own credential.
WHY:  rules HW-1 to HW-13 and HW-22 of ``spec/c4/health-watch.c4``. Each test carries its
      rule ID first in its docstring.
HOW:  the network is replaced at the two seams the module reaches it through:
      ``edge.health.reach`` (a TCP connect, a TLS handshake, the hop reading) and the SSH
      connection class, plus a fake prober. Nothing here opens a socket. Nodes and hops are
      created through the API, so the records are the ones the product writes.
"""

import dataclasses
import datetime

import pytest
from sqlalchemy import func, select

from control.app.models import (
    Credential,
    NodeState,
    NodeTransport,
    ProbeCredential,
    TransportPurpose,
)
from control.app.services import health_checks, nodes, probe_credentials, users
from control.app.services.health_checks import Check, Level, Outcome, Reason
from control.app.services.prober import TunnelAnswer
from control.app.settings import Settings
from edge.bootstrap import NodeUnreachable
from edge.registry import HopReading

from .conftest import GENERATED_SSH_KEY

NOW = datetime.datetime(2026, 12, 14, 12, 0, tzinfo=datetime.UTC)
ENTRY_ADDRESS = "192.0.2.20"
LEAF_ADDRESS = "192.0.2.10"
FETCH_URL = "https://fetch.example.com/ip"
HOP_NAME = "amneziawg"

HOP_PARAMS = {
    "port": 51820,
    "mtu": 1280,
    "junk_packet_count": 4,
    "junk_packet_min_size": 40,
    "junk_packet_max_size": 80,
    "init_packet_magic_header": 1020327352,
    "response_packet_magic_header": 2060487442,
    "underload_packet_magic_header": 3679305607,
    "transport_packet_magic_header": 1436947798,
}


class FakeNetwork:
    """What the node answers, and a record of what it was asked."""

    def __init__(self) -> None:
        self.tcp_open = True
        self.handshake = True
        self.ssh_works = True
        self.hop: HopReading | None = HopReading(
            latest_handshake=int(NOW.timestamp()) - 10, received_bytes=10, sent_bytes=10
        )
        self.tcp_calls: list[tuple[str, int]] = []
        self.handshake_names: list[str] = []
        self.hop_asked_about: list[str] = []

    async def tcp_accepts(self, host, port, *, timeout):
        self.tcp_calls.append((host, port))
        return self.tcp_open

    async def tls_handshake_completes(self, host, port, *, server_name, timeout):
        self.handshake_names.append(server_name)
        return self.handshake

    async def read_hop(self, connection, *, name, question):
        self.hop_asked_about.append(name)
        return self.hop


class FakeConnection:
    def __init__(self, network: FakeNetwork) -> None:
        self._network = network

    async def __aenter__(self):
        if not self._network.ssh_works:
            raise NodeUnreachable("no")
        return self

    async def __aexit__(self, *_):
        return None


class FakeProber:
    def __init__(self, answer: TunnelAnswer | None) -> None:
        self.answer = answer
        self.asked = 0

    async def tunnel(self, request):
        self.asked += 1
        return self.answer


@pytest.fixture
def network(monkeypatch) -> FakeNetwork:
    fake = FakeNetwork()
    monkeypatch.setattr(health_checks.reach, "tcp_accepts", fake.tcp_accepts)
    monkeypatch.setattr(
        health_checks.reach, "tls_handshake_completes", fake.tls_handshake_completes
    )
    monkeypatch.setattr(health_checks.reach, "read_hop", fake.read_hop)
    monkeypatch.setattr(health_checks, "NodeConnection", lambda target: FakeConnection(fake))
    return fake


@pytest.fixture
def watch_settings(settings: Settings) -> Settings:
    return settings.model_copy(
        update={
            "prober_url": "http://prober.invalid",
            "probe_fetch_url": FETCH_URL,
            "health_hop_max_handshake_age": 300.0,
        }
    )


async def a_node(client, session, *, name, address, params, state=NodeState.ACTIVE) -> str:
    created = await client.post(
        "/api/nodes",
        json={
            "name": name,
            "address": address,
            "location_label": "Testland",
            "ssh_host": address,
            "ssh_private_key": GENERATED_SSH_KEY,
            "resolver": "192.0.2.53",
        },
    )
    assert created.status_code == 201, created.text
    node_id = created.json()["id"]
    enabled = await client.post(
        f"/api/nodes/{node_id}/transports",
        json={"transport_name": "vless-reality", "params": params},
    )
    assert enabled.status_code == 201, enabled.text
    await nodes.set_node_state(session, node_id=node_id, state=state)
    return node_id


async def with_a_hop(client, entry_id: str) -> str:
    created = await client.post(
        "/api/nodes",
        json={"name": "leaf-nl", "address": LEAF_ADDRESS, "location_label": "NL"},
    )
    leaf_id = created.json()["id"]
    established = await client.post(
        "/api/hops",
        json={
            "entry_node_id": entry_id,
            "leaf_node_id": leaf_id,
            "transport_name": HOP_NAME,
            "entry_params": {
                **HOP_PARAMS,
                "tunnel_address": "10.44.0.1/24",
                "peer_tunnel_address": "10.44.0.2/24",
            },
            "leaf_params": {
                **HOP_PARAMS,
                "tunnel_address": "10.44.0.2/24",
                "peer_tunnel_address": "10.44.0.1/24",
            },
        },
    )
    assert established.status_code == 201, established.text
    return leaf_id


async def place_probe_credential(session, node_id: str, *, placed: bool = True) -> str:
    """Mint the watch's credential on the node's user-facing row; returns its subject."""
    node = await nodes.get_node(session, node_id)
    row = next(t for t in node.transports if t.purpose == TransportPurpose.USERS)
    credential = await probe_credentials.ensure(session, row)
    if placed:
        credential.placed_at = NOW
    await session.commit()
    return credential.subject


async def run(session, node_id, settings, *, prober=None, previous_hop=None):
    session.expire_all()
    node = await nodes.get_node(session, node_id)
    return await health_checks.run_node_checks(
        session, node, settings=settings, prober=prober, now=NOW, previous_hop=previous_hop
    )


def one(report, check: Check, transport: str | None = None):
    found = [
        r
        for r in report.results
        if r.check is check and (transport is None or r.transport == transport)
    ]
    assert len(found) == 1, (check, report.results)
    return found[0]


async def test_every_address_and_port_comes_from_the_node_record(
    client, session, reality_params, network, watch_settings
) -> None:
    """HW-1: the address dialled and the port tried are the record's, none written in code."""
    node_id = await a_node(
        client, session, name="entry", address=ENTRY_ADDRESS, params=reality_params
    )

    await run(session, node_id, watch_settings)

    assert network.tcp_calls == [(ENTRY_ADDRESS, reality_params["port"])]


async def test_a_port_that_refuses_is_a_plain_failure_of_that_transport(
    client, session, reality_params, network, watch_settings
) -> None:
    """HW-2: a port that refuses or times out fails at the address level."""
    node_id = await a_node(
        client, session, name="entry", address=ENTRY_ADDRESS, params=reality_params
    )
    network.tcp_open = False

    report = await run(session, node_id, watch_settings)

    port = one(report, Check.PORT)
    assert (port.level, port.outcome, port.reason) == (Level.PLAIN, Outcome.FAIL, Reason.NO_ANSWER)
    # The handshake was not asked of a port that did not accept: could not ask, not "no".
    assert one(report, Check.HANDSHAKE).outcome is Outcome.UNKNOWN
    assert network.handshake_names == []


async def test_an_open_port_in_front_of_a_dead_daemon_is_not_healthy(
    client, session, reality_params, network, watch_settings
) -> None:
    """HW-3: the port accepts, the transport's own handshake does not complete."""
    node_id = await a_node(
        client, session, name="entry", address=ENTRY_ADDRESS, params=reality_params
    )
    network.handshake = False

    report = await run(session, node_id, watch_settings)

    assert one(report, Check.PORT).outcome is Outcome.PASS
    handshake = one(report, Check.HANDSHAKE)
    assert (handshake.level, handshake.outcome) == (Level.PLAIN, Outcome.FAIL)
    # The name presented is the one the TRANSPORT's package declared for these params.
    assert network.handshake_names == ["www.example.com"]


async def test_a_udp_port_is_reported_as_not_askable_rather_than_failed(
    client, session, reality_params, network, watch_settings, monkeypatch
) -> None:
    """HW-2: a transport that binds no TCP port has no plain TCP answer to give."""
    from edge.registry import Layer4, discover

    node_id = await a_node(
        client, session, name="entry", address=ENTRY_ADDRESS, params=reality_params
    )
    real = discover()
    udp_only = {
        name: dataclasses.replace(meta, listens_on=frozenset({Layer4.UDP}))
        for name, meta in real.items()
    }
    monkeypatch.setattr(health_checks, "discover", lambda: udp_only)

    report = await run(session, node_id, watch_settings)

    port = one(report, Check.PORT)
    assert (port.outcome, port.reason) == (Outcome.UNKNOWN, Reason.NOT_A_TCP_PORT)
    assert network.tcp_calls == []


async def test_a_tunnel_that_fails_while_the_port_passes_fails_inside_the_protocol(
    client, session, reality_params, network, watch_settings
) -> None:
    """HW-4: the in-protocol fetch fails with the plain level green: failure INSIDE."""
    node_id = await a_node(
        client, session, name="entry", address=ENTRY_ADDRESS, params=reality_params
    )
    await place_probe_credential(session, node_id)
    prober = FakeProber(TunnelAnswer(fetched=False, exit_address=None))

    report = await run(session, node_id, watch_settings, prober=prober)

    assert one(report, Check.PORT).outcome is Outcome.PASS
    tunnel = one(report, Check.TUNNEL)
    assert (tunnel.level, tunnel.outcome, tunnel.reason) == (
        Level.INSIDE,
        Outcome.FAIL,
        Reason.FETCH_FAILED,
    )
    assert prober.asked == 1


async def test_a_tunnel_that_carries_traffic_out_of_the_right_node_passes(
    client, session, reality_params, network, watch_settings
) -> None:
    """HW-4/HW-5: a leaf is expected to exit from itself."""
    node_id = await a_node(
        client, session, name="leaf", address=LEAF_ADDRESS, params=reality_params
    )
    await place_probe_credential(session, node_id)
    prober = FakeProber(TunnelAnswer(fetched=True, exit_address=LEAF_ADDRESS))

    report = await run(session, node_id, watch_settings, prober=prober)

    assert one(report, Check.TUNNEL).outcome is Outcome.PASS


async def test_an_entry_is_expected_to_exit_from_its_hops_leaf(
    client, session, reality_params, network, watch_settings
) -> None:
    """HW-5: the exit address that counts is the exit node's record address."""
    entry_id = await a_node(
        client, session, name="entry", address=ENTRY_ADDRESS, params=reality_params
    )
    await with_a_hop(client, entry_id)
    await place_probe_credential(session, entry_id)

    through_leaf = await run(
        session,
        entry_id,
        watch_settings,
        prober=FakeProber(TunnelAnswer(fetched=True, exit_address=LEAF_ADDRESS)),
    )
    leaked_at_home = await run(
        session,
        entry_id,
        watch_settings,
        prober=FakeProber(TunnelAnswer(fetched=True, exit_address=ENTRY_ADDRESS)),
    )

    assert one(through_leaf, Check.TUNNEL).outcome is Outcome.PASS
    wrong = one(leaked_at_home, Check.TUNNEL)
    assert (wrong.outcome, wrong.reason) == (Outcome.FAIL, Reason.WRONG_EXIT)


@pytest.mark.parametrize("placed", [False, True])
async def test_a_node_not_yet_applied_with_the_probe_credential_could_not_be_asked(
    client, session, reality_params, network, watch_settings, placed
) -> None:
    """HW-27: no placed probe credential is "could not ask": never a failure."""
    node_id = await a_node(
        client, session, name="leaf", address=LEAF_ADDRESS, params=reality_params
    )
    if not placed:
        # Minted but never pushed: the node has not been given it.
        await place_probe_credential(session, node_id, placed=False)
    prober = FakeProber(TunnelAnswer(fetched=False, exit_address=None))

    report = await run(session, node_id, watch_settings, prober=prober)

    tunnel = one(report, Check.TUNNEL)
    assert (tunnel.outcome, tunnel.reason) == (Outcome.UNKNOWN, Reason.NOT_PLACED)
    assert prober.asked == 0


async def test_without_a_prober_or_a_fetch_url_the_inside_level_could_not_be_asked(
    client, session, reality_params, network, watch_settings
) -> None:
    """HW-26: the prober's address is configuration; with none, the inside level is unknown."""
    node_id = await a_node(
        client, session, name="leaf", address=LEAF_ADDRESS, params=reality_params
    )
    await place_probe_credential(session, node_id)

    no_prober = await run(session, node_id, watch_settings, prober=None)
    no_url = await run(
        session,
        node_id,
        watch_settings.model_copy(update={"probe_fetch_url": None}),
        prober=FakeProber(None),
    )
    prober_down = await run(session, node_id, watch_settings, prober=FakeProber(None))

    assert one(no_prober, Check.TUNNEL).reason is Reason.NO_PROBER
    assert one(no_url, Check.TUNNEL).reason is Reason.NO_FETCH_URL
    down = one(prober_down, Check.TUNNEL)
    assert (down.outcome, down.reason) == (Outcome.UNKNOWN, Reason.PROBER_UNAVAILABLE)


# --- the hop, and SSH ----------------------------------------------------------------


def reading(*, age: float, received: int = 10, sent: int = 10) -> HopReading:
    return HopReading(
        latest_handshake=int(NOW.timestamp() - age), received_bytes=received, sent_bytes=sent
    )


def judge(hop, previous=None, max_age=300.0):
    return health_checks.judge_hop(hop, previous=previous, now=NOW, max_handshake_age=max_age)


def test_a_hop_with_a_recent_handshake_and_moving_bytes_is_alive() -> None:
    """HW-6: recent handshake and bytes moving between two readings."""
    before = reading(age=10, received=100, sent=100)
    assert judge(reading(age=10, received=150, sent=100), before) == (Outcome.PASS, Reason.OK)
    assert judge(reading(age=10)) == (Outcome.PASS, Reason.OK)


def test_a_hop_is_dead_when_no_handshake_was_ever_made() -> None:
    """HW-6: no handshake at all."""
    hop = HopReading(latest_handshake=None, received_bytes=0, sent_bytes=0)
    assert judge(hop) == (Outcome.FAIL, Reason.HOP_NEVER_SHOOK_HANDS)


def test_a_hop_is_dead_when_its_handshake_is_older_than_the_configured_age() -> None:
    """HW-6: the age comes from configuration, not a constant."""
    assert judge(reading(age=301)) == (Outcome.FAIL, Reason.HOP_HANDSHAKE_STALE)
    assert judge(reading(age=301), max_age=600.0) == (Outcome.PASS, Reason.OK)


def test_a_hop_is_dead_when_its_bytes_did_not_move_between_readings() -> None:
    """HW-6: counters that did not move are a hop failure even with a fresh handshake."""
    same = reading(age=10, received=100, sent=100)
    assert judge(same, same) == (Outcome.FAIL, Reason.HOP_BYTES_STILL)


def test_counters_that_went_down_are_a_recreated_interface_not_a_still_hop() -> None:
    """HW-6: a counter reset is not "still"; the handshake decides whether it is alive."""
    before = reading(age=10, received=900, sent=900)
    assert judge(reading(age=10, received=5, sent=5), before) == (Outcome.PASS, Reason.OK)


async def test_a_cut_hop_fails_while_both_ends_answer_on_their_ports(
    client, session, reality_params, network, watch_settings
) -> None:
    """HW-6: ports pass, SSH passes, the hop reads dead: the hop alone fails."""
    entry_id = await a_node(
        client, session, name="entry", address=ENTRY_ADDRESS, params=reality_params
    )
    await with_a_hop(client, entry_id)
    network.hop = reading(age=3600)

    report = await run(session, entry_id, watch_settings)

    assert one(report, Check.PORT).outcome is Outcome.PASS
    assert one(report, Check.SSH).outcome is Outcome.PASS
    hop = one(report, Check.HOP)
    assert (hop.outcome, hop.reason) == (Outcome.FAIL, Reason.HOP_HANDSHAKE_STALE)
    assert network.hop_asked_about == [HOP_NAME]
    # The reading is handed back, aggregates only, for the next pass to compare against.
    assert report.hop == network.hop


async def test_only_an_entry_with_a_hop_is_asked_about_one(
    client, session, reality_params, network, watch_settings
) -> None:
    """HW-6: a node with no hop gets no hop result and no hop reading."""
    node_id = await a_node(
        client, session, name="leaf", address=LEAF_ADDRESS, params=reality_params
    )

    report = await run(session, node_id, watch_settings)

    assert all(r.check is not Check.HOP for r in report.results)
    assert network.hop_asked_about == []
    assert report.hop is None


async def test_a_node_ssh_cannot_reach_is_reported_as_one_that_cannot_be_applied(
    client, session, reality_params, network, watch_settings
) -> None:
    """HW-8/HW-9: SSH refused is the failure; the hop it could not read is "could not ask"."""
    entry_id = await a_node(
        client, session, name="entry", address=ENTRY_ADDRESS, params=reality_params
    )
    await with_a_hop(client, entry_id)
    network.ssh_works = False

    report = await run(session, entry_id, watch_settings)

    ssh = one(report, Check.SSH)
    assert (ssh.level, ssh.outcome, ssh.reason) == (
        Level.PLAIN,
        Outcome.FAIL,
        Reason.SSH_UNREACHABLE,
    )
    hop = one(report, Check.HOP)
    assert (hop.outcome, hop.reason) == (Outcome.UNKNOWN, Reason.SSH_UNREACHABLE)
    # Its transports still serve, and the report says so: SSH alone is what failed.
    assert one(report, Check.PORT).outcome is Outcome.PASS
    assert [r.check for r in report.failing()] == [Check.SSH]


async def test_a_hop_the_transport_cannot_read_is_could_not_ask(
    client, session, reality_params, network, watch_settings
) -> None:
    """HW-9: a reading that could not be taken is neither pass nor failure."""
    entry_id = await a_node(
        client, session, name="entry", address=ENTRY_ADDRESS, params=reality_params
    )
    await with_a_hop(client, entry_id)
    network.hop = None

    report = await run(session, entry_id, watch_settings)

    hop = one(report, Check.HOP)
    assert (hop.outcome, hop.reason) == (Outcome.UNKNOWN, Reason.HOP_UNREADABLE)


# --- which nodes are dialled ----------------------------------------------------------


@pytest.mark.parametrize("state", [NodeState.DRAFT, NodeState.RETIRED])
async def test_a_draft_or_retired_node_is_never_dialled(
    client, session, reality_params, network, watch_settings, state
) -> None:
    """HW-10: only active and degraded nodes are watched."""
    node_id = await a_node(
        client, session, name="parked", address=LEAF_ADDRESS, params=reality_params, state=state
    )

    report = await run(session, node_id, watch_settings)

    assert report is None
    assert network.tcp_calls == []


async def test_a_pass_over_the_fleet_covers_active_and_degraded_nodes_only(
    client, session, reality_params, network, watch_settings
) -> None:
    """HW-10: the fleet pass selects by state."""
    active = await a_node(
        client, session, name="a", address="192.0.2.1", params=reality_params
    )
    degraded = await a_node(
        client,
        session,
        name="b",
        address="192.0.2.2",
        params={**reality_params, "port": 9443},
        state=NodeState.DEGRADED,
    )
    await a_node(
        client,
        session,
        name="c",
        address="192.0.2.3",
        params={**reality_params, "port": 7443},
        state=NodeState.DRAFT,
    )

    reports = await health_checks.run_fleet_checks(
        session, settings=watch_settings, prober=None, now=NOW
    )

    assert {r.node_id for r in reports} == {active, degraded}


# --- the probe's own credential --------------------------------------------------------


async def test_the_probe_credential_is_in_no_user_table(
    client, session, reality_params, network, watch_settings
) -> None:
    """HW-11/HW-13: minted per transport, in a table no user count or link limit reads."""
    node_id = await a_node(
        client, session, name="leaf", address=LEAF_ADDRESS, params=reality_params
    )
    await client.post("/api/users", json={"nickname": "kolya"})
    users_before = (await client.get("/api/users")).json()
    credentials_before = await session.scalar(select(func.count()).select_from(Credential))

    subject = await place_probe_credential(session, node_id, placed=False)

    assert subject
    assert await session.scalar(select(func.count()).select_from(ProbeCredential)) == 1
    assert (
        await session.scalar(select(func.count()).select_from(Credential))
    ) == credentials_before
    assert (await client.get("/api/users")).json() == users_before
    assert len(await users.list_users(session)) == len(users_before)


async def test_minting_the_probe_credential_twice_keeps_the_first(
    client, session, reality_params, network, watch_settings
) -> None:
    """HW-11: a credential already placed on a node must not be replaced by a re-run."""
    node_id = await a_node(
        client, session, name="leaf", address=LEAF_ADDRESS, params=reality_params
    )
    first = await place_probe_credential(session, node_id, placed=False)
    second = await place_probe_credential(session, node_id, placed=False)

    assert first == second
    assert await session.scalar(select(func.count()).select_from(ProbeCredential)) == 1


async def test_the_probe_credential_goes_with_its_transport(
    client, session, reality_params, network, watch_settings
) -> None:
    """HW-13: removing a transport removes the watch's identity on it."""
    node_id = await a_node(
        client, session, name="leaf", address=LEAF_ADDRESS, params=reality_params
    )
    await place_probe_credential(session, node_id, placed=False)
    row = (await session.execute(select(NodeTransport))).scalars().unique().first()

    await session.delete(row)
    await session.commit()

    assert await session.scalar(select(func.count()).select_from(ProbeCredential)) == 0


# --- what a result may say ---------------------------------------------------------------


async def test_no_result_names_an_address_a_credential_or_a_user(
    client, session, reality_params, network, watch_settings
) -> None:
    """HW-22: results are built from closed vocabularies; nothing they hold is a destination."""
    entry_id = await a_node(
        client, session, name="entry", address=ENTRY_ADDRESS, params=reality_params
    )
    await with_a_hop(client, entry_id)
    subject = await place_probe_credential(session, entry_id)
    network.tcp_open = False

    report = await run(
        session,
        entry_id,
        watch_settings,
        prober=FakeProber(TunnelAnswer(fetched=False, exit_address=LEAF_ADDRESS)),
    )

    text = repr(report.results)
    for forbidden in (ENTRY_ADDRESS, LEAF_ADDRESS, subject, FETCH_URL, "kolya"):
        assert forbidden not in text
    assert all(isinstance(r.reason, Reason) for r in report.results)


async def test_one_nodes_tunnels_are_asked_one_at_a_time(
    client, session, reality_params, network, watch_settings
) -> None:
    """HW-26: two tunnels on one node never overlap, so one timeout covers one tunnel."""
    import asyncio

    node_id = await a_node(
        client, session, name="leaf", address=LEAF_ADDRESS, params=reality_params
    )
    second = await client.post(
        f"/api/nodes/{node_id}/transports",
        json={
            "transport_name": "vless-reality",
            "params": {**reality_params, "port": 9443},
        },
    )
    assert second.status_code == 201, second.text
    session.expire_all()
    node = await nodes.get_node(session, node_id)
    for row in node.transports:
        credential = await probe_credentials.ensure(session, row)
        credential.placed_at = NOW
    await session.commit()

    class Overlapping(FakeProber):
        running = 0
        most = 0

        async def tunnel(self, request):
            type(self).running += 1
            type(self).most = max(type(self).most, type(self).running)
            await asyncio.sleep(0.05)
            type(self).running -= 1
            return TunnelAnswer(fetched=True, exit_address=LEAF_ADDRESS)

    report = await run(session, node_id, watch_settings, prober=Overlapping(None))

    assert len([r for r in report.results if r.check is Check.TUNNEL]) == 2
    assert Overlapping.most == 1


async def test_a_disabled_hop_end_does_not_decide_where_the_exit_is(
    client, session, reality_params, network, watch_settings
) -> None:
    """HW-5: a hop end switched off is not the entry's way out, as the hop reading has it."""
    entry_id = await a_node(
        client, session, name="entry", address=ENTRY_ADDRESS, params=reality_params
    )
    await with_a_hop(client, entry_id)
    await place_probe_credential(session, entry_id)
    end = (
        await session.execute(
            select(NodeTransport).where(NodeTransport.purpose == TransportPurpose.RELAY_ENTRY)
        )
    ).scalar_one()
    end.enabled = False
    await session.commit()

    report = await run(
        session,
        entry_id,
        watch_settings,
        prober=FakeProber(TunnelAnswer(fetched=True, exit_address=ENTRY_ADDRESS)),
    )

    assert one(report, Check.TUNNEL).outcome is Outcome.PASS
    assert all(r.check is not Check.HOP for r in report.results)


@pytest.mark.parametrize("name", ["vless-reality", "vless-xhttp"])
async def test_ht_9_tcp_hop_needs_a_matching_exit(
    client, session, reality_params, network, watch_settings, name
):
    """HT-9: the watch needs traffic through the selected exit even when its socket answers."""
    entry = await a_node(
        client, session, name="entry", address=ENTRY_ADDRESS, params=reality_params
    )
    leaf = await client.post("/api/nodes", json={
        "name": "leaf", "address": LEAF_ADDRESS, "location_label": "fixture",
    })
    pair = await client.post("/api/hops", json={
        "entry_node_id": entry, "leaf_node_id": leaf.json()["id"], "transport_name": name,
        "entry_params": {}, "leaf_params": reality_params,
    })
    assert pair.status_code == 201
    await place_probe_credential(session, entry)
    for address, expected in ((ENTRY_ADDRESS, Outcome.FAIL), (LEAF_ADDRESS, Outcome.PASS)):
        report = await run(session, entry, watch_settings,
                           prober=FakeProber(TunnelAnswer(fetched=True, exit_address=address)))
        assert one(report, Check.HOP).outcome is expected
    assert one(await run(session, entry, watch_settings), Check.HOP).outcome is Outcome.UNKNOWN


async def test_ht_9_mixed_readings_stay_with_the_probed_listener(monkeypatch):
    """HT-9: a shared success cannot mark an unprobed or broken dedicated hop healthy."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    entry = SimpleNamespace(id="entry", state=NodeState.ACTIVE)
    ends = [
        SimpleNamespace(id=name, config_name=name, dedicated=name != "shared", enabled=True,
                        purpose=TransportPurpose.RELAY_ENTRY, transport_name="vless-xhttp")
        for name in ("shared", "private", "unread")
    ]
    rows = [health_checks._Row("ordinary", None, None, None, object(), LEAF_ADDRESS),
            health_checks._Row("bound", None, None, None, object(), ENTRY_ADDRESS, "private")]
    monkeypatch.setattr(health_checks, "_rows", AsyncMock(return_value=rows))
    monkeypatch.setattr(health_checks.relay, "hop_ends", AsyncMock(return_value=ends))
    monkeypatch.setattr(health_checks, "_ssh_and_hop", AsyncMock(return_value=([], None)))
    report = await health_checks.run_node_checks(
        None, entry, settings=SimpleNamespace(health_connect_timeout=1), now=NOW,
        prober=FakeProber(TunnelAnswer(fetched=True, exit_address=LEAF_ADDRESS)),
    )
    observations = {r.transport: r.outcome for r in report.results if r.check == Check.HOP}
    assert observations == {
        "shared": Outcome.PASS, "private": Outcome.FAIL, "unread": Outcome.UNKNOWN,
    }
