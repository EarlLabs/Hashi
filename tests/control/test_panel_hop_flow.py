"""Review a hop through the same actions on the map and Hops.

WHAT: exercise cancellation, stale reviews and saving a pending pair.
WHY: a review must bind the actual leg without moving any host.
HOW: inspect the signed panel form and the persisted configuration separately.
"""

import datetime
import json
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from control.app.errors import DomainError
from control.app.models import Node, NodeState, NodeTransport, TransportPurpose
from control.app.panel.routes import TEMPLATES
from control.app.services import console, hop_editor, relay, topology

from .conftest import TEST_SECRET_KEY, a_hop, a_hop_transport, hop_side, two_nodes


def ticket(response):
    assert response.status_code == 200, response.text
    assert "Review hop" in response.text and "cancel" in response.text
    return re.search(r'name="confirmation" value="([^"]+)"', response.text)[1]


def test_review_controls():
    """PM-4: only the confirmation form can send a signed review."""
    html = TEMPLATES.get_template("panel/hop_review.html").render(
        effect="From <one> to two", confirmation="ticket", values={"port": "4321"},
        action="/panel/hops",
    )
    assert 'hx-sync="this:drop"' in html
    assert "From &lt;one&gt; to two" in html
    assert 'name="confirmation" value="ticket"' in html
    assert 'data-close-dialog' in html and ">back<" in html and ">apply hop<" in html


async def check_saved_selection(client, response, hop, target):
    assert response.status_code == 200
    key = f"hop-{hop}"
    assert json.loads(response.headers["HX-Trigger"])["nodes-changed"]["inspect"] == key
    url = response.headers["HX-Push-Url"]
    assert url == f"/panel/?inspect={key}"
    page = await client.get(url, headers={"HX-Request": "true", "HX-Target": target})
    assert f'value="{key}"' in page.text.split('id="fleet-selection"')[1]
    assert ('id="view"' in page.text) == (target == "main")


async def test_connect_review_and_stale_confirmation(client, session):
    """PM-4, PM-5: cancel, back and stale or tampered confirmation write neither end."""
    entry, leaf = await two_nodes(client)
    form = dict(entry_node_id=entry, leaf_node_id=leaf, transport_name=a_hop_transport())
    for side, own, peer in (("entry", "10.44.0.1/24", "10.44.0.2/24"),
                            ("leaf", "10.44.0.2/24", "10.44.0.1/24")):
        form.update({f"{side}-{key}": str(value) for key, value in hop_side(own, peer).items()})
    path = "/panel/hops"
    review = await client.post(path, data=form)
    signed = {**form, "confirmation": ticket(review)}
    assert "entry-1" in review.text and "exit-1" in review.text
    assert "UDP 51820" in review.text and "shared" in review.text
    assert await relay.list_hops(session) == []
    back = await client.post(path, data={**signed, "revise": "yes"})
    assert 'name="leaf-port"' in back.text and 'name="confirmation"' not in back.text
    altered = await client.post(path, data={**signed, "leaf-port": "51821"})
    assert altered.status_code == 422 and 'name="confirmation"' not in altered.text
    (await session.get(Node, leaf)).name = "renamed"
    await session.commit()
    assert (await client.post(path, data=signed)).status_code == 422
    assert await relay.list_hops(session) == []

    headers = {"HX-Request": "true", "HX-Target": "dialog-slot"}
    url = f"/panel/hops/new?entry_node_id={entry}&leaf_node_id={leaf}"
    dialog = (await client.get(url, headers=headers)).text
    for field, selected in (("entry_node_id", entry), ("leaf_node_id", leaf)):
        select = dialog.split(f'name="{field}"')[1].split("</select>")[0]
        assert f'value="{selected}" selected' in select
    signed["confirmation"] = ticket(await client.post(path, data=form, headers=headers))
    saved = await client.post(path, data=signed, headers=headers)
    near, far = (await relay.list_hops(session))[0]
    await check_saved_selection(client, saved, near.id, "main")
    existing = (await client.get(url, headers=headers)).text
    assert f'hx-post="/panel/hops/{near.id}/edit"' in existing
    assert (await client.post(path, data=signed, headers=headers)).status_code == 422


async def test_edit_pending_port(client, anonymous, session, monkeypatch):
    """PM-4: keep both IDs, credentials and entry socket. A port save never pushes."""
    hop = await a_hop(client)
    path = f"/panel/hops/{hop}/edit"
    for page in ("/panel/hops", f"/panel/?inspect=hop-{hop}"):
        assert f'hx-get="{path}"' in (await client.get(page)).text
    assert (await anonymous.get(path)).status_code == 303
    assert (await anonymous.post(path)).status_code == 303
    push = AsyncMock()
    monkeypatch.setattr("control.app.services.rotation._push", push)
    near, far = (await relay.list_hops(session))[0]
    old = (near.id, far.id, near.secrets, far.secrets, near.params.copy())
    form = {"port": "51821"}
    review = await client.post(path, data=form)
    confirmed = {**form, "confirmation": ticket(review)}
    assert "UDP 51820" in review.text and "UDP 51821" in review.text
    assert review.text.count("entry-1") >= 2 and review.text.count("exit-1") >= 2
    assert (await client.post(path, data={**confirmed, "port": "51822"})).status_code == 422
    await session.refresh(far)
    assert far.params["port"] == 51820
    saved = await client.post(path, data=confirmed, headers={"HX-Request": "true"})
    await check_saved_selection(client, saved, hop, "main")
    assert "apply both nodes" in saved.text
    assert (await client.post(path, data=confirmed)).status_code == 422
    session.expire_all()
    near, far = (await relay.list_hops(session))[0]
    assert (near.id, far.id, near.secrets, far.secrets, near.params) == old
    assert far.params["port"] == 51821 and not near.applied_at and not far.applied_at
    push.assert_not_awaited()


@pytest.mark.parametrize("change", ["applied", "private", "broken"])
async def test_failed_edit_preserves_pair(client, session, change):
    """PM-5: re-read both ends and refuse a change to an ineligible pair."""
    hop = await a_hop(client)
    path = f"/panel/hops/{hop}/edit"
    form = {"port": "51823"}
    form["confirmation"] = ticket(await client.post(path, data=form))
    near, far = (await relay.list_hops(session))[0]
    if change == "applied":
        near.applied_at = datetime.datetime.now(datetime.UTC)
    elif change == "private":
        near.dedicated = far.dedicated = True
    else:
        far.peer_node_transport_id = None
    await session.commit()
    response = await client.post(path, data=form)
    assert response.status_code == 422 and 'name="confirmation"' not in response.text
    await session.refresh(far)
    assert far.params["port"] == 51820
    assert await session.get(NodeTransport, hop)


@pytest.fixture
def draft_fleet(monkeypatch):
    """Use the installed profile and renderer with an empty placement query."""
    settings = SimpleNamespace(secret_key=TEST_SECRET_KEY)
    monkeypatch.setattr(relay, "bound_settings", lambda: settings)
    hosts = {key: Node(id=key, name=key, location_label=key, state=NodeState.DRAFT,
                       address=f"192.0.2.{i}") for i, key in enumerate(("near", "far"), 1)}
    session = MagicMock(spec=AsyncSession)
    session.get.side_effect = lambda model, key, **kw: hosts.get(key)
    result = session.execute.return_value = MagicMock()
    result.first.return_value = None
    result.all.return_value = []
    result.scalars.return_value.unique.return_value = []
    proposal = dict(
        entry_node_id="near", leaf_node_id="far", transport_name=a_hop_transport(),
        entry_params=hop_side("10.44.0.1/24", "10.44.0.2/24"),
        leaf_params=hop_side("10.44.0.2/24", "10.44.0.1/24"),
    )
    return session, settings, hosts, proposal


async def test_real_transport_review_with_no_other_placements(draft_fleet):
    """PM-4, PM-5: exercise the installed validator, renderer and signature without host I/O."""
    session, settings, hosts, proposal = draft_fleet
    result = session.execute.return_value
    values = {"leaf-port": "51820"}
    review = await hop_editor.connect(session, settings, values, None, **proposal)
    assert "UDP 51820" in review["effect"]
    session.add_all.assert_not_called()
    session.commit.assert_not_awaited()
    with pytest.raises(DomainError, match="review expired"):
        await hop_editor.connect(session, settings, {"leaf-port": "51822"},
                                 review["confirmation"], **proposal)
    with pytest.raises(DomainError, match="review expired"):
        await hop_editor.connect(session, settings, values, "invalid", **proposal)
    session.commit.assert_not_awaited()
    def assign_ids():
        near, far = session.add_all.call_args.args[0]
        near.id, far.id = "entry", "leaf"

    session.flush.side_effect = assign_ids
    key = await hop_editor.connect(session, settings, values, review["confirmation"], **proposal)
    session.flush.side_effect = None
    session.commit.assert_awaited_once()
    near, far = session.add_all.call_args.args[0]
    assert key == near.id == "entry"
    hosts.update({near.id: near, far.id: far})
    original = far.params.copy()
    new = {"port": "51821"}
    edit = await hop_editor.change_draft(session, settings, near.id, new, None)
    assert "UDP 51820" in edit["effect"] and "UDP 51821" in edit["effect"]
    assert far.params == original
    with pytest.raises(DomainError, match="different leaf port"):
        await hop_editor.change_draft(session, settings, near.id, {"port": "51820"}, None)
    with pytest.raises(DomainError, match="valid port"):
        await hop_editor.change_draft(session, settings, near.id, {"port": "70000"}, None)
    with pytest.raises(DomainError, match="review expired"):
        await hop_editor.change_draft(session, settings, near.id,
                                     {**new, "leaf_node_id": "other"}, edit["confirmation"])
    assert far.params == original
    # The second result set is the current placement revision on both hosts.
    result.all.side_effect = [[], [("another-placement",)]]
    with pytest.raises(DomainError, match="review expired"):
        await hop_editor.change_draft(session, settings, near.id, new, edit["confirmation"])
    result.all.side_effect = None
    near.dedicated = far.dedicated = True
    with pytest.raises(DomainError, match="Dedicated"):
        await hop_editor.change_draft(session, settings, near.id, new, edit["confirmation"])
    near.dedicated = far.dedicated = False
    near.applied_at = datetime.datetime.now(datetime.UTC)
    with pytest.raises(DomainError, match="before either end"):
        await hop_editor.change_draft(session, settings, near.id, new, edit["confirmation"])
    near.applied_at = None
    assert far.params == original
    session.commit.assert_awaited_once()
    await hop_editor.change_draft(session, settings, near.id, new, edit["confirmation"])
    assert far.params == {**original, "port": 51821}
    assert session.commit.await_count == 2


def test_leaf_picker_keeps_entry_and_protocol_fixed():
    """PM-4: a real selection, including the configured leaf on read-only legs."""
    hop = SimpleNamespace(id="h", entry_node="near", leaf_node="far", transport=a_hop_transport(),
                          dedicated=False, state="pending", port=51820)
    template = TEMPLATES.get_template("panel/edit_hop_dialog.html")
    for restriction in (None, "Already applied"):
        page = template.render(hop=hop, entry_id="a", leaf_id="b", entry_port="51819",
                               leaves=[("c", "new <exit>")], restriction=restriction,
                               transports=[a_hop_transport()])
        assert re.findall(r'<label [^>]+>(.*?)</label>', page) == [
            "Entry", "Leaf", "Transport", "Port",
        ]
        for field in ("entry_node_id", "transport_name", "leaf_node_id", "port"):
            control = re.search(rf'<(?:select|input) [^>]*name="{field}"[^>]*>', page)[0]
            assert ("disabled" in control) == bool(
                restriction or field in {"entry_node_id", "transport_name"}
            )
        assert 'value="b" selected' in page
        assert ("new &lt;exit&gt;" in page) == (not restriction)
        assert ">tear down<" in page


async def test_move_draft_leaf_on_map(client, session):
    """PM-4, PM-5: cancel and stale confirmation keep the old target. The map keeps its key."""
    hop = await a_hop(client)
    path = f"/panel/hops/{hop}/edit"
    near, far = (await relay.list_hops(session))[0]
    before = (near.id, far.id, near.node_id, far.node_id, near.params, far.params,
              near.secrets, far.secrets, near.updated_at)
    target = Node(name="replacement", address="192.0.2.34", location_label="Testland")
    retired = Node(name="retired", address="192.0.2.35", location_label="Testland",
                   state=NodeState.RETIRED)
    session.add_all([target, retired])
    await session.commit()
    page = (await client.get(path)).text
    assert f'value="{target.id}"' in page and retired.id not in page
    assert f'value="{far.node_id}" selected' in page
    form = {"leaf_node_id": target.id, "port": "51823"}
    for invalid in (near.node_id, retired.id, "missing"):
        assert (await client.post(path, data={**form, "leaf_node_id": invalid})).status_code == 422
    review = await client.post(path, data=form)
    signed = {**form, "confirmation": ticket(review)}
    for item in ("exit-1", "192.0.2.10", "UDP 51820", "replacement", "192.0.2.34",
                 "UDP 51823", a_hop_transport(), "shared listeners"):
        assert item in review.text
    back = await client.post(path, data={**signed, "revise": "yes"})
    assert f'value="{target.id}" selected' in back.text and 'name="confirmation"' not in back.text
    await session.refresh(far)
    assert far.node_id == before[3] and far.params == before[5]
    target.address = "192.0.2.36"
    await session.commit()
    stale = await client.post(path, data=signed)
    assert stale.status_code == 422 and 'name="confirmation"' not in stale.text
    await session.refresh(far)
    assert far.node_id == before[3] and far.params == before[5]
    review = await client.post(path, data=form)
    assert "192.0.2.36" in review.text
    signed["confirmation"] = ticket(review)
    saved = await client.post(path, data=signed, headers={"HX-Request": "true"})
    await check_saved_selection(client, saved, hop, "fleet")
    assert "nodes-changed" in saved.headers["HX-Trigger"] and "apply both nodes" in saved.text
    target_id = target.id
    session.expire_all()
    near, far = (await relay.list_hops(session))[0]
    assert (near.id, far.id, near.node_id, far.node_id) == (*before[:3], target_id)
    assert near.params == before[4] and far.params == {**before[5], "port": 51823}
    assert (near.secrets, far.secrets) == before[6:8]
    assert relay.paired(near, far) and near.updated_at != before[8]
    assert not near.applied_at and not far.applied_at
    assert "192.0.2.36:51823" in relay.render_end(near, far)
    page = (await client.get(f"/panel/?inspect=hop-{hop}", headers={
        "HX-Request": "true", "HX-Target": "fleet",
    })).text
    detail = page.split('id="fleet-selection"')[1]
    assert f'value="hop-{hop}"' in detail and "replacement" in detail and "exit-1" not in detail
    assert "pending apply" in detail and f'data-to="node-{target_id}"' in page
    assert (await client.post(path, data=signed)).status_code == 422

async def test_draft_move_rechecks_placement_and_host_writers(draft_fleet):
    """PM-4, PM-5: render the new endpoint, keep the old one until a valid confirmation."""
    session, settings, hosts, proposal = draft_fleet
    near, far, _ = await relay.prepare_hop(session, **proposal)
    near.id, far.id = "entry", "leaf"
    near.peer_node_transport_id, far.peer_node_transport_id = far.id, near.id
    target = Node(id="spare", name="replacement", location_label="Testland",
                  address="192.0.2.38", state=NodeState.DRAFT)
    hosts.update({near.id: near, far.id: far, target.id: target})
    original = (near.secrets, far.secrets, near.params.copy(), far.params.copy())
    values = {"leaf_node_id": target.id, "port": "51820"}

    async def submit(confirmation=None):
        return await hop_editor.change_draft(session, settings, near.id, values, confirmation)

    for attribute, invalid in (("owner_user_id", "private"), ("state", NodeState.RETIRED),
                               ("declared_role", "Entry")):
        old = getattr(target, attribute)
        setattr(target, attribute, invalid)
        with pytest.raises(DomainError, match="public leaf"):
            await submit()
        setattr(target, attribute, old)
    review = await submit()
    assert "192.0.2.2" in review["effect"] and "192.0.2.38" in review["effect"]
    assert far.node is hosts["far"] and not target.transports
    ticket = review["confirmation"]
    result = session.execute.return_value
    result.all.side_effect = [[], [("stale",)]]
    with pytest.raises(DomainError, match="review expired"):
        await submit(ticket)
    result.all.side_effect = None
    conflict = NodeTransport(id="other", node=target, node_id=target.id, enabled=True,
                             config_name=far.config_name, transport_name=far.transport_name,
                             params=far.params.copy())
    result.scalars.return_value.unique.return_value = [conflict]
    with pytest.raises(DomainError, match="already listens"):
        await submit(ticket)
    conflict.params["port"] += 1
    with pytest.raises(DomainError, match="same range"):
        await submit(ticket)
    conflict.params = hop_side("10.47.0.1/24", "10.47.0.2/24", 51821)
    session.scalar.return_value = False
    with pytest.raises(DomainError, match="apply is updating"):
        await submit(ticket)
    session.commit.assert_not_awaited()
    assert far.node is hosts["far"] and far.node_id == "far"
    assert (near.secrets, far.secrets, near.params, far.params) == original
    session.scalar.return_value = True
    await submit((await submit())["confirmation"])
    session.commit.assert_awaited_once()
    assert relay.paired(near, far) and far.node is target and far.node_id == target.id
    assert far.config_name != conflict.config_name
    assert (near.secrets, far.secrets, near.params, far.params) == original
    assert f"{target.address}:51820" in relay.render_end(near, far)


@pytest.mark.parametrize("dedicated", [False, True])
@pytest.mark.parametrize("damage", ["entry", "leaf", "disabled-entry", "disabled-leaf",
                                    "orphan-entry", "orphan-leaf"])
async def test_hops_and_map_share_surviving_end_ids(dedicated, damage, monkeypatch):
    """PM-3, PM-4: never borrow the other end's name, socket or ID on broken links."""
    def end(key, purpose, peer, port):
        return SimpleNamespace(
            id=key, node_id=f"node-{key}", name=key, address="192.0.2.1", state="active",
            private=False, location_label="Testland", country=None, provider=None, health=None,
            checked_at=None, last_probe_at=None, probe_failed=False,
            transport_name=a_hop_transport(),
            config_name=key, purpose=purpose, port=port, peer_node_transport_id=peer,
            applied=datetime.datetime.now(datetime.UTC), enabled=damage != f"disabled-{key}",
            dedicated=dedicated, bound_hop_id=None,
        )

    near = end("entry", TransportPurpose.RELAY_ENTRY, "leaf", "51820")
    far = end("leaf", TransportPurpose.RELAY_LEAF, "entry", "51821")
    rows = [row for row in (near, far) if damage != f"orphan-{row.peer_node_transport_id}"]
    for row in rows:
        if row.id == damage or len(rows) == 1:
            row.peer_node_transport_id = None
    session = MagicMock(spec=AsyncSession)
    result = MagicMock()
    result.__iter__.return_value = rows
    session.execute.side_effect = [MagicMock(), result]
    hops = await console.hop_rows(session)
    for row in rows:
        row.applied = True
    fleet = topology._assemble(rows, None)
    disabled = damage.startswith("disabled")
    expected = {"entry"} if disabled else {row.id for row in rows}
    assert {hop.id for hop in hops} == expected
    assert set(fleet.legs) == {f"hop-{key}" for key in expected}
    table = TEMPLATES.get_template("panel/hops_table.html").render(hops=hops)
    for hop in hops:
        assert f'/?inspect=hop-{hop.id}#fleet-detail' in table
        assert f'/panel/hops/{hop.id}/edit' in table
        leg = fleet.legs[f"hop-{hop.id}"]
        assert hop.state == leg.state == ("disabled" if disabled else "incomplete")
        assert hop.since is None and hop.dedicated == dedicated
        assert (hop.entry_id, hop.leaf_id) == (leg.source, leg.target)
        assert hop.entry_node == ("entry" if leg.source else "missing entry")
        assert hop.leaf_node == ("leaf" if leg.target else None)
        assert hop.port == ("51821" if leg.target else None)
        assert hop.entry_port == ("51820" if leg.source else None)
        if not disabled:
            # Even the dangling side of a one-way pointer must not fetch or
            # display the other node as a peer in the edit form.
            monkeypatch.setattr(console, "hop_row", AsyncMock(return_value=hop))
            session.get.reset_mock()
            session.get.return_value = near if leg.source else far
            context = await hop_editor.editor(session, hop.id)
            session.get.assert_awaited_once_with(NodeTransport, hop.id)
            assert (context["entry_id"], context["leaf_id"]) == (leg.source, leg.target)
            page = TEMPLATES.get_template("panel/edit_hop_dialog.html").render(**context)
            assert "incomplete" in page and ">review<" not in page
            assert ("node-leaf" in page) == bool(leg.target)
            assert ("node-entry" in page) == bool(leg.source)
