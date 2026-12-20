"""Scoped user and link dialogs.

WHAT: The authenticated panel's creation, selection, handoff and count paths.
WHY: Only a requested handoff may contain a bearer URL. A named link cannot
     add access, and configured users exist independently of traffic.
HOW: Render with synthetic records, then exercise the panel on PostgreSQL
     with listener-free nodes. No host operations are required.
"""

import datetime
import re
from types import SimpleNamespace

from sqlalchemy import select

from control.app.models import Node, NodeState, NodeTransport, User
from control.app.panel.routes import TEMPLATES
from control.app.services import access, subscriptions, topology


def test_access_dialog_fields_and_handoff():
    user = SimpleNamespace(nickname="Alex", id="a", is_active=True,
                           link_limit=None, effective_link_limit=15)
    public = SimpleNamespace(id="p", name="Public", provider="Demo", owner_user_id=None)
    private = SimpleNamespace(id="v", name="Private", provider=None, owner_user_id="a")
    fleet = [public, private]

    def render(template, **context):
        return TEMPLATES.get_template(f"panel/{template}_dialog.html").render(
            fleet=fleet, csrf_token="fixture", **context
        )

    new = render("add_user", scope=access.UserScope())
    assert 'name="name"' in new and 'name="allPublic" checked' in new
    assert 'id="individualPublic" hidden disabled' in new
    assert 'name="private_ids" value="v"' in new and "Primary owner" not in new
    assert new.index("save user") < new.index("Details") < new.index('name="nicknames"')
    edit = render("add_user", user=user, scope=access.UserScope(False, ["p"], ["v"]))
    assert 'hx-post="/panel/users/a/access"' in edit
    assert "checked disabled" in edit and "Primary owner" in edit
    link = SimpleNamespace(id="l", is_active=True, inherit_scope=True, label="mobile")
    manage = render("user_links", user=user, issued=[link], active_count=1,
                    access_label="Public", included=["Public"], values={})
    assert "open link" in manage and "/sub/" not in manage
    assert "edit access" in manage and "revoke link" in manage and "save limit" in manage
    form = render("link_scope", eligible=[public], user=user, inherit=True)
    assert 'value="public" checked' in form and "data-node-picks hidden disabled" in form
    assert 'name="node" value="p"' in form and "Private" not in form
    shown = render("link_result", user=user, selected=link, inherit=True,
                   handed={"links": [{"url": "/sub/fixture"}]}, included=["Public"])
    assert 'data-copy-from="subscription-url-1"' in shown and "/sub/fixture" in shown
    assert "Currently included · Public" in shown and "/links/l/access" in shown


async def test_scoped_panel_creation_and_link_intersection(client, anonymous, session):
    owner = User(nickname="Owner")
    session.add(owner)
    await session.flush()
    public = Node(name="North", address="north.test", location_label="N", state=NodeState.ACTIVE)
    private = Node(name="East", address="east.test", location_label="E", state=NodeState.ACTIVE,
                   owner_user_id=owner.id)
    other = Node(name="West", address="west.test", location_label="W", state=NodeState.ACTIVE)
    session.add_all([public, private, other])
    await session.commit()
    new = "/panel/users/new"
    assert (await anonymous.get(new)).status_code == 303
    assert (await client.post(new, data={"name": "Alex"})).status_code == 403
    form = await client.get(new)
    token = re.search(r'name="csrf_token" value="([^"]+)"', form.text)[1]

    async def submit(url, **data):
        return await client.post(url, data={**data, "csrf_token": token},
                                 headers={"HX-Request": "true"})

    assert (await submit(new, name="Alex")).status_code == 422
    saved = await submit(new, name="Alex", public_ids=public.id, private_ids=private.id)
    assert saved.status_code == 200 and saved.headers["HX-Trigger"] == "users-created"
    assert "Link 1 was issued" in saved.text and "/sub/" not in saved.text
    user_id = await session.scalar(select(User.id).where(User.nickname == "Alex"))
    path = f"/panel/users/{user_id}"
    inventory = f"/api/users/{user_id}/links"
    first, = (await client.get(inventory)).json()
    assert await access.effective_node_ids(session, user_id) == {public.id, private.id}
    assert (await submit(new, name="aLeX", allPublic="on")).status_code == 422
    form = await client.get(f"{path}/links/new")
    assert "East" in form.text and "North" in form.text and "West" not in form.text
    for invalid in ({"scope": "pick"}, {"scope": "pick", "node": other.id},
                    {"scope": "public", "node": public.id}):
        assert (await submit(f"{path}/links/new", **invalid)).status_code == 422
    custom = await submit(f"{path}/links/new", scope="pick", node=private.id)
    assert custom.status_code == 200 and "Currently included · East" in custom.text
    _, second = (await client.get(inventory)).json()
    assert second["url"] in custom.text and first["url"] not in custom.text
    updated = await submit(f"{path}/access", public_ids=other.id)
    assert "users-changed" in updated.headers["HX-Trigger"]
    for link, included in [(first, "West"), (second, "none")]:
        result = await client.get(f"{path}/subscription", params={"link_id": link["id"]})
        assert link["url"] in result.text and f"Currently included · {included}" in result.text
    edit = f"{path}/links/{second['id']}/access"
    assert (await submit(edit, scope="pick", node=private.id)).status_code == 422
    result = await submit(edit, scope="public")
    assert second["url"] in result.text and "Currently included · West" in result.text
    assert len((await client.get(inventory)).json()) == 2


async def test_profile_counts_effective_people_and_links_without_traffic(session):
    user = User(nickname="Alex")
    other = User(nickname="Other", all_public=False)
    node = Node(name="North", address="north.test", location_label="N", state=NodeState.ACTIVE)
    east = Node(name="East", address="east.test", location_label="E", state=NodeState.ACTIVE)
    session.add_all([user, other, node, east])
    await session.flush()
    first = subscriptions.issue(session, user)
    second = subscriptions.issue(session, user, label="mobile")
    subscriptions.issue(session, other)
    await session.flush()

    async def counts(names, links):
        await session.flush()
        station = (await topology.profile(session, node.id)).selected_node
        assert (station.user_names, station.users, station.links) == (names, len(names), links)

    await counts(("Alex",), 2)
    for name in ("one", "two"):
        session.add(NodeTransport(node_id=node.id, config_name=name,
                                  transport_name="vless-reality"))
    await counts(("Alex",), 2)
    await access.set_link_scope(session, user.id, second.id, node_ids=[east.id])
    await counts(("Alex",), 1)
    node.state = NodeState.DEGRADED
    await counts(("Alex",), 0)
    node.state = NodeState.ACTIVE
    first.revoked_at = datetime.datetime.now(datetime.UTC)
    await counts(("Alex",), 0)
    user.revoked_at = first.revoked_at
    await counts((), 0)
