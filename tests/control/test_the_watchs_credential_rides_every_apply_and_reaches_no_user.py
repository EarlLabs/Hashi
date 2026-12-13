"""M43.1 — the watch's own credential is placed by apply and rotation, and seen by no user.

WHAT: ``apply`` and ``rotation`` place the probe credential on each enabled user-facing
      transport; ``/sub/{token}``, the users list and the panel's counts never see it.
WHY:  HW-11 (placed by every apply and by a rotation, so the probe is never locked out),
      HW-12 (in no subscription), HW-13 (in no user count and no link limit), and the
      wg-family address decision recorded at ``probe_credentials.probe_address``.
HOW:  the shared ``accepting_nodes`` harness completes an apply without a host; the server
      config is read back through ``render_for_node``, the same function the push uses.
"""

import base64
import json

import pytest
from sqlalchemy import func, select

from control.app.models import Credential, NodeState, NodeTransport, ProbeCredential
from control.app.services import apply, nodes, probe_credentials
from edge.registry import discover

from .conftest import GENERATED_SSH_KEY

ADDRESS = "192.0.2.77"


async def an_applied_node_with_a_user(client, session, reality_params):
    created = await client.post(
        "/api/nodes",
        json={
            "name": "leaf-nl",
            "address": ADDRESS,
            "location_label": "Testland",
            "ssh_host": ADDRESS,
            "ssh_private_key": GENERATED_SSH_KEY,
        },
    )
    node_id = created.json()["id"]
    await client.post(
        f"/api/nodes/{node_id}/transports",
        json={"transport_name": "vless-reality", "params": reality_params},
    )
    user_id = (await client.post("/api/users", json={"nickname": "kolya"})).json()["id"]
    token = (
        (await client.get(f"/api/users/{user_id}/subscription")).json()["url"].rsplit("/", 1)[-1]
    )
    applied = await client.post(f"/api/nodes/{node_id}/apply")
    assert applied.status_code == 200, applied.text
    session.expire_all()
    return node_id, token


async def the_probe(session) -> ProbeCredential:
    session.expire_all()
    return (await session.execute(select(ProbeCredential))).scalar_one()


async def server_clients(session, node_id) -> list[str]:
    session.expire_all()
    node = await nodes.get_node(session, node_id)
    config = json.loads(next(iter((await apply.render_for_node(session, node)).values())))
    return [
        client["id"]
        for inbound in config["inbounds"]
        for client in inbound["settings"].get("clients", [])
    ]


async def test_an_apply_places_the_probe_credential_beside_the_users(
    client, session, reality_params, accepting_nodes
) -> None:
    """HW-11: the pushed server config authorises the probe, and the row says it is placed."""
    node_id, _ = await an_applied_node_with_a_user(client, session, reality_params)

    probe = await the_probe(session)

    assert probe.placed_at is not None
    clients = await server_clients(session, node_id)
    assert probe.subject in clients
    assert len(clients) == 2  # the user, and the watch


async def test_a_second_apply_keeps_the_same_probe_credential(
    client, session, reality_params, accepting_nodes
) -> None:
    """HW-11: a re-apply never locks the probe out by minting another identity."""
    node_id, _ = await an_applied_node_with_a_user(client, session, reality_params)
    first = (await the_probe(session)).subject

    assert (await client.post(f"/api/nodes/{node_id}/apply")).status_code == 200

    assert (await the_probe(session)).subject == first
    assert first in await server_clients(session, node_id)


async def test_a_key_rotation_places_a_fresh_probe_credential(
    client, session, reality_params, accepting_nodes
) -> None:
    """HW-11: rotation re-mints the watch's identity with the users' and pushes it."""
    node_id, _ = await an_applied_node_with_a_user(client, session, reality_params)
    before = (await the_probe(session)).subject
    row_id = (await session.execute(select(NodeTransport.id))).scalar_one()

    rotated = await client.post(f"/api/transports/{row_id}/rotate-keys")
    assert rotated.status_code == 200, rotated.text

    probe = await the_probe(session)
    assert probe.subject != before
    assert probe.placed_at is not None
    clients = await server_clients(session, node_id)
    assert probe.subject in clients
    assert before not in clients


async def test_the_probe_credential_is_in_no_subscription(
    client, session, reality_params, accepting_nodes
) -> None:
    """HW-12: the user's link carries their own entry only."""
    _, token = await an_applied_node_with_a_user(client, session, reality_params)
    probe = await the_probe(session)

    body = base64.b64decode((await client.get(f"/sub/{token}")).text).decode()

    assert probe.subject not in body
    assert len([line for line in body.splitlines() if line.strip()]) == 1


async def test_the_probe_credential_is_in_no_user_count_and_no_link_limit(
    client, session, reality_params, accepting_nodes
) -> None:
    """HW-13: users, links, credentials per user and the panel's served count are unmoved."""
    await an_applied_node_with_a_user(client, session, reality_params)

    users = (await client.get("/api/users")).json()
    assert len(users) == 1
    table = " ".join((await client.get("/panel/users/table")).text.split())
    # One user on one transport: exactly the credential they were granted, not the watch's.
    assert "1 / 1" in table, table
    assert await session.scalar(select(func.count()).select_from(Credential)) == 1
    # And the link limit is exactly the configured one: the user already holds one link,
    # so the default limit leaves room for the rest and refuses the one past it.
    limit = users[0]["link_limit"] if users[0].get("link_limit") else 5
    for number in range(limit - 1):
        made = await client.post(f"/api/users/{users[0]['id']}/links", json={"label": str(number)})
        assert made.status_code == 201, made.text
    refused = await client.post(f"/api/users/{users[0]['id']}/links", json={"label": "over"})
    assert refused.status_code >= 400, refused.text


def test_a_wireguard_family_probe_takes_the_address_past_the_pool_not_a_slot() -> None:
    """HW-13: the probe's tunnel address is outside the pool users are counted against."""
    meta = discover()["amneziawg"]
    assert meta.peer_address is not None
    row = NodeTransport(
        transport_name="amneziawg",
        params={"peer_tunnel_address": "10.44.0.2/24", "tunnel_address": "10.44.0.1/24"},
        pool_size=5,
    )

    assert probe_credentials.probe_address(row) == "10.44.0.7/24"


def test_a_probe_with_no_address_left_in_the_tunnel_is_not_placed() -> None:
    """HW-27: a pool that fills its network leaves no address, so the row is unplaceable."""
    row = NodeTransport(
        transport_name="amneziawg",
        params={"peer_tunnel_address": "10.44.0.2/30", "tunnel_address": "10.44.0.1/30"},
        pool_size=1,
    )
    # The /30 holds .1 (the interface), .2 (the pool) and .3 (the broadcast).
    assert probe_credentials.probe_address(row) is None
    held = ProbeCredential(node_transport_id="x", subject="s", secrets="{}")
    assert probe_credentials.rendered_for(held, row) is None


def test_a_transport_with_no_per_consumer_address_needs_none() -> None:
    """HW-11: a VLESS row carries the probe with no address at all."""
    row = NodeTransport(transport_name="vless-reality", params={})
    assert probe_credentials.probe_address(row) is None
    held = ProbeCredential(node_transport_id="x", subject="s", secrets="{}")
    assert probe_credentials.rendered_for(held, row) is not None


@pytest.mark.parametrize("state", [NodeState.DRAFT])
async def test_minting_waits_for_an_apply(client, session, reality_params, state) -> None:
    """HW-11: nothing is minted for a node nobody has applied."""
    created = await client.post(
        "/api/nodes",
        json={"name": "n", "address": ADDRESS, "location_label": "T"},
    )
    await client.post(
        f"/api/nodes/{created.json()['id']}/transports",
        json={"transport_name": "vless-reality", "params": reality_params},
    )
    assert await session.scalar(select(func.count()).select_from(ProbeCredential)) == 0
