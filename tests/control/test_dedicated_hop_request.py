import pytest
from pydantic import ValidationError

from control.app.api.schemas import HopCreate


def test_pn_5_dedicated_hop_requires_explicit_boolean():
    """PN-5: a standard request never selects dedicated routing implicitly."""
    ends = dict(entry_node_id="entry", leaf_node_id="leaf", transport_name="wg",
                entry_params={}, leaf_params={})
    assert HopCreate(**ends).dedicated is False
    assert HopCreate(**ends, dedicated=True).dedicated is True
    with pytest.raises(ValidationError):
        HopCreate(**ends, dedicated="true")


@pytest.mark.asyncio
async def test_pn_8_malformed_binding_refuses_a_default():
    """PN-8: a missing, foreign, or non-reciprocal binding refuses a route."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from control.app.errors import DomainError
    from control.app.models import TransportPurpose
    from control.app.services import relay

    row = SimpleNamespace(purpose=TransportPurpose.USERS, dedicated=True,
                          bound_hop_id="near", node_id="entry")
    near = SimpleNamespace(id="near", dedicated=True, node_id="entry",
                           purpose=TransportPurpose.RELAY_ENTRY,
                           peer_node_transport_id="far", transport_name="test")
    far = SimpleNamespace(id="far", dedicated=True, node_id="leaf",
                          purpose=TransportPurpose.RELAY_LEAF,
                          peer_node_transport_id="different", transport_name="test")
    for rows in ([None], [near, far]):
        with pytest.raises(DomainError):
            await relay.bound_peer(AsyncMock(get=AsyncMock(side_effect=rows)), row)


@pytest.mark.asyncio
async def test_pn_6_pn_7_pn_8_tables_are_selected_by_persisted_hop_id(monkeypatch):
    """PN-6, PN-7, PN-8: two private sources keep distinct tables across a reordered load."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from control.app.models import TransportPurpose
    from control.app.services import relay
    from edge.egress import HOP_ROUTE_TABLE

    ends = [
        SimpleNamespace(id=key, dedicated=dedicated, transport_name="amneziawg",
                        hop_machine_id=None, purpose=TransportPurpose.RELAY_ENTRY,
                        tunnel_address=source)
        for key, dedicated, source in (
            ("ordinary", False, "10.1.0.1/24"),
            ("first", True, "10.2.0.1/24"),
            ("second", True, "10.3.0.1/24"),
        )
    ]
    monkeypatch.setattr(relay, "hop_ends", AsyncMock(side_effect=[ends, ends[::-1]]))
    monkeypatch.setattr(relay, "hop_view", lambda end: end)
    entry = SimpleNamespace(id="entry")
    routes = await relay.routes_for_entry(None, entry)
    assert routes == await relay.routes_for_entry(None, entry)
    assert routes["ordinary"].table == int(HOP_ROUTE_TABLE)
    assert len({route.table for route in routes.values()}) == len(ends)
    assert routes["second"].source == "10.3.0.1"


@pytest.mark.asyncio
async def test_pn_5_pinned_entry_changes_during_ownership_checkpoint(monkeypatch):
    """PN-5, PN-3: changing the entry pin across a checkpoint refuses publication."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock

    from control.app.errors import DomainError
    from control.app.services import apply, nodes

    entry = SimpleNamespace(id="entry", ssh_host_key="original", owner_delivery_pending=False)
    leaf = SimpleNamespace(id="leaf", ssh_host_key="leaf-pin",
                           owner_delivery_pending=False, owner_user_id="current")
    hosts = {host.id: host for host in (entry, leaf)}

    async def lock(session, node_id):
        return hosts[node_id]

    async def changed_host():
        entry.ssh_host_key = "replacement"

    session = SimpleNamespace(expire_all=Mock(), commit=changed_host)
    monkeypatch.setattr(nodes, "_lock_owner_assignment", lock)
    monkeypatch.setattr(nodes, "_dedicated_listeners", AsyncMock(return_value=[
        SimpleNamespace(node_id=entry.id)
    ]))
    monkeypatch.setattr(apply, "pin_owner_delivery", AsyncMock(return_value=False))
    monkeypatch.setattr(apply, "prepare_owner_delivery", AsyncMock(return_value=True))
    publish = AsyncMock()
    monkeypatch.setattr(apply, "publish_owner_delivery", publish)
    with pytest.raises(DomainError, match="SSH host identity changed"):
        await nodes._set_bound_owner(session, leaf, None)
    assert leaf.owner_user_id == "current"
    publish.assert_not_awaited()
