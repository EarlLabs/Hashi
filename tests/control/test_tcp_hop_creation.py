"""Exercise registry choices, panel reviews and machine identities without host I/O."""

import base64
import json

import pytest
from sqlalchemy import func, select

from control.app.models import Credential, NodeState, NodeTransport
from control.app.services import nodes, relay, topology, transports

from ._panel_dom import dom, one
from .conftest import confirm_panel_hop, two_nodes


def test_ht_1_registry_choices():
    """HT-1: the chooser includes each supported TCP profile and AmneziaWG."""
    assert set(transports.hop_transports()) == {"amneziawg", "vless-xhttp", "vless-reality"}


@pytest.mark.parametrize("transport", ["vless-reality", "vless-xhttp"])
async def test_ht_1_ht_3_ht_4_ht_5_tcp_pair(client, session, reality_params, transport):
    """HT-1 HT-3 HT-4 HT-5: place a pair atomically with a private machine identity."""
    panel = await client.get("/panel/hops/new")
    assert 'value="vless-xhttp" selected' in panel.text
    field = f"hop-{transport}-leaf-server_names"
    assert f'aria-describedby="{field}-hint"' in panel.text
    assert f'id="{field}-hint">Separate multiple values with commas.' in panel.text
    ids = []
    for index in range(3):
        response = await client.post("/api/nodes", json={
            "name": f"fixture-{index}", "address": f"192.0.2.{index + 1}",
            "location_label": "fixture",
        })
        assert response.status_code == 201
        ids.append(response.json()["id"])
    payload = dict(entry_node_id=ids[0], leaf_node_id=ids[1], transport_name=transport,
                   entry_params={}, leaf_params=reality_params)
    response = await client.post("/api/hops", json=payload)
    assert response.status_code == 201
    entry, leaf = [await session.get(NodeTransport, response.json()[side]["id"])
                   for side in ("entry", "leaf")]
    assert entry.hop_machine_id and entry.hop_machine_id == leaf.hop_machine_id
    assert entry.hop_machine_id not in response.text
    assert "private_key" not in response.text
    assert await session.scalar(select(func.count()).select_from(Credential)) == 0
    payload["entry_node_id"] = ids[2]
    refused = await client.post("/api/hops", json=payload)
    assert refused.status_code == 409
    assert await session.scalar(select(func.count()).select_from(NodeTransport)) == 2
    offered = await client.post(f"/api/nodes/{ids[0]}/transports", json={
        "transport_name": "vless-reality", "params": reality_params,
    })
    assert offered.status_code == 201
    for node_id in ids[:2]:
        await nodes.set_node_state(session, node_id=node_id, state=NodeState.ACTIVE)
    user = await client.post("/api/users", json={"nickname": "fixture-user"})
    link = await client.get(f"/api/users/{user.json()['id']}/subscription")
    token = link.json()["url"].rsplit("/", 1)[-1]
    sub = await client.get(f"/sub/{token}")
    document = base64.b64decode(sub.text).decode()
    assert len(document.splitlines()) == 1
    assert entry.hop_machine_id not in document
    assert await session.scalar(select(func.count()).select_from(Credential)) == 1

    form = {f"{transport}-leaf-{k}": str(v) for k, v in reality_params.items()}
    form.update({f"{transport}-leaf-server_names": "www.example.com",
                 f"{transport}-leaf-port": "8444", "entry_node_id": ids[2],
                 "leaf_node_id": ids[1], "transport_name": transport})
    saved = await confirm_panel_hop(client, form)
    assert saved.status_code == 200
    assert await session.scalar(select(func.count()).select_from(NodeTransport)) == 5


@pytest.mark.parametrize("transport", ["vless-reality", "vless-xhttp"])
async def test_tcp_draft_port_review_keeps_the_profile_and_pair(
    client, session, reality_params, transport,
):
    """PM-4, HT-5: the entry dials the reviewed leaf port with the same machine identity."""
    entry, leaf = await two_nodes(client)
    created = await client.post("/api/hops", json={
        "entry_node_id": entry, "leaf_node_id": leaf, "transport_name": transport,
        "entry_params": {}, "leaf_params": reality_params,
    })
    assert created.status_code == 201
    hop = created.json()["entry"]["id"]
    path = f"/panel/hops/{hop}/edit"
    near = await session.get(NodeTransport, hop)
    identity = near.hop_machine_id
    review = await client.post(path, data={"port": "8444"})
    assert review.status_code == 200 and identity not in review.text
    assert "TCP 8443" in review.text and "TCP 8444" in review.text
    assert (await relay.peer_of(session, near)).params["port"] == 8443
    ticket = one(dom(review.text), ".//input[@name='confirmation']").get("value")
    saved = await client.post(path, data={"port": "8444", "confirmation": ticket})
    assert saved.status_code == 200
    session.expire_all()
    near = await session.get(NodeTransport, hop)
    far = await relay.peer_of(session, near)
    assert near.transport_name == far.transport_name == transport
    assert near.hop_machine_id == far.hop_machine_id == identity
    dial = json.loads(relay.render_end(near, far))["outbounds"][0]
    listener = json.loads(relay.render_end(far, near))["inbounds"][0]
    assert dial["settings"]["vnext"][0]["port"] == listener["port"] == 8444
    fleet = await topology.read(session)
    leg = fleet.legs[f"hop-{hop}"]
    assert leg.local_socket == "outbound only" and leg.socket == "TCP 8444"
    assert identity not in repr(fleet)


@pytest.mark.parametrize("name", ["vless-reality", "vless-xhttp"])
async def test_ht_4_ht_5_machine_settings_per_pair(name, monkeypatch, reality_params):
    """HT-4 HT-5: independent pairs have distinct credentials and a leaf-only listener."""
    from unittest.mock import AsyncMock

    from control.app.models import Node
    from edge.registry import profile

    hosts = [Node(id=str(i), address=f"node{i}.example.test", location_label="fixture",
                  name=f"n{i}") for i in (1, 2)]
    monkeypatch.setattr(relay, "bound_settings", lambda: None)
    claim = AsyncMock(return_value=name)
    monkeypatch.setattr(relay.placement, "claim", claim)
    pairs = [await relay._tcp_hop_ends(None, profile(name), *hosts, {}, reality_params, False)
             for _ in range(2)]
    first, second = pairs
    assert first[0].hop_machine_id != second[0].hop_machine_id
    for entry, leaf in pairs:
        assert entry.hop_machine_id == leaf.hop_machine_id
        assert entry.params == {}
        assert leaf.params["port"] == reality_params["port"]
        assert "private_key" not in leaf.params
        assert "private_key" in nodes.render_params(leaf)


@pytest.mark.parametrize("addresses", [
    ("2001:db8::1", "2001:0db8::1"),
    ("leaf.example.test", "LEAF.example.test."),
])
async def test_ht_3_equivalent_endpoints_leave_no_rows(client, session, reality_params, addresses):
    """HT-3: equivalent endpoints are rejected before either relay end is written."""
    ids = []
    for i, address in enumerate(addresses):
        created = await client.post("/api/nodes", json={
            "name": f"fixture-{i}", "address": address, "location_label": "fixture",
        })
        assert created.status_code == 201
        ids.append(created.json()["id"])
    refused = await client.post("/api/hops", json={
        "entry_node_id": ids[0], "leaf_node_id": ids[1], "transport_name": "vless-xhttp",
        "entry_params": {}, "leaf_params": reality_params,
    })
    assert refused.status_code == 400
    assert "distinct addresses" in refused.text
    assert await session.scalar(select(func.count()).select_from(NodeTransport)) == 0


def test_ht_3_endpoint_keys():
    """HT-3: IP spelling and DNS case do not create a second endpoint."""
    from control.app.services.relay import _endpoint_key

    assert _endpoint_key("2001:0db8::1") == _endpoint_key("2001:db8::1")
    assert _endpoint_key("Leaf.example.test.") == _endpoint_key("leaf.example.test")
    assert _endpoint_key("entry.example.test") != _endpoint_key("leaf.example.test")

@pytest.mark.parametrize("name", ["vless-reality", "vless-xhttp"])
async def test_ht_7_ht_8_entry_pair_and_closed_states(name, monkeypatch, reality_params):
    """HT-7 HT-8: render the exact leaf and close on missing, inconsistent or disabled peers."""
    from unittest.mock import AsyncMock

    from control.app.models import Node, TransportPurpose
    from edge.registry import profile

    hosts = [Node(id=str(i), address=f"node{i}.example.test", location_label="fixture",
                  name=f"n{i}") for i in (1, 2)]
    monkeypatch.setattr(relay, "bound_settings", lambda: None)
    monkeypatch.setattr(relay.placement, "claim", AsyncMock(return_value=name))
    near, far = await relay._tcp_hop_ends(None, profile(name), *hosts, {}, reality_params, False)
    near.id, far.id = "near", "far"
    near.peer_node_transport_id, far.peer_node_transport_id = far.id, near.id
    session = AsyncMock()
    session.get.return_value = far

    outbound = json.loads(await relay.tcp_entry_config(session, near))["outbounds"][0]
    assert outbound["settings"]["vnext"][0]["address"] == hosts[1].address
    leaf = json.loads(relay.render_end(far, near))
    assert leaf["inbounds"][0]["settings"]["clients"][0]["id"] == near.hop_machine_id
    far.enabled = False
    closed = [{"protocol": "blackhole"}]
    assert json.loads(await relay.tcp_entry_config(session, near))["outbounds"] == closed
    far.enabled = True
    far.peer_node_transport_id = None
    assert json.loads(await relay.tcp_entry_config(session, near))["outbounds"] == closed
    session.get.return_value = None
    assert json.loads(await relay.tcp_entry_config(session, near))["outbounds"] == closed

    near.dedicated = far.dedicated = True
    listener = NodeTransport(node_id=near.node_id, dedicated=True, bound_hop_id=near.id,
                             purpose=TransportPurpose.USERS)
    for peer in (far, None):
        session.get.side_effect = [near, peer]
        selected = await relay.exit_through_hop(session, hosts[0], listener)
        assert selected.outbound == closed[0]
