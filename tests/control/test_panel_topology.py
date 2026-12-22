"""PM-1 through PM-3 at the operator's usual panel URL.

Seed the shared and dedicated exits together so mixing up two instances of
the same transport, or projecting the dedicated recipient, is observable.
"""

import datetime
import re
from unittest.mock import AsyncMock

from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from control.app.models import Node, NodeTransport, User
from control.app.models.health import HealthStatus, NodeHealth
from control.app.services import nodes, topology

from ._panel_dom import dom, one, text_of
from .conftest import a_hop, a_hop_transport, hop_side

MAP = {"HX-Request": "true", "HX-Target": "fleet"}


async def test_map_reads_only_topology_columns():
    """PM-2: project the ownership flag, port and health without loading private records."""
    session = AsyncMock()
    session.execute.return_value = []
    assert not (await topology.read(session)).nodes
    statement = session.execute.call_args.args[0]
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "owner_user_id IS NOT NULL" in sql and sql.count("owner_user_id") == 1
    assert "last_probe_finding IS NOT NULL" in sql and sql.count("last_probe_finding") == 1
    assert "params ->>" in sql and sql.count("params ") == 1
    for private in (
        "ssh_", "secrets", "credentials", "users.", "state_detail",
        "hop_received", "hop_sent", "handshake", "node_health_results",
    ):
        assert private not in sql


async def test_map_needs_a_session_and_handles_a_stale_link(client, anonymous):
    """PM-2: a stale selection never becomes the label or an unauthenticated preview."""
    for headers in ({}, MAP):
        denied = await anonymous.get("/panel/?inspect=node-gone", headers=headers)
        assert denied.status_code == 303 and denied.headers["location"] == "/panel/login"
    response = await client.get("/panel/?inspect=node-gone", headers=MAP)
    assert "no longer configured" in response.text
    assert "node-gone" not in response.text
    assert "No nodes yet" in response.text
    assert "<html" not in response.text
    assert response.headers["cache-control"] == "no-store"


async def test_private_and_shared_legs_have_distinct_selections(client, session, reality_params):
    """PM-1: the map names each placement. PM-2: no identity, raw parameters or counters."""
    shared = await a_hop(client)
    entry = await session.scalar(select(Node.id).where(Node.name == "entry-1"))
    await nodes.set_resolver(session, node_id=entry, resolver="192.0.2.53")
    user = (await client.post("/api/users", json={"nickname": "private-recipient"})).json()
    far = Node(name="private <exit>", address="2001:db8::23", location_label="Testland",
               owner_user_id=user["id"])
    session.add(far)
    await session.flush()
    now = datetime.datetime.now(datetime.UTC)
    session.add(NodeHealth(node_id=far.id, status=HealthStatus.DOWN, checked_at=now,
                           changed_at=now, hop_received_bytes=777777777))
    await session.commit()
    enabled = await client.post(f"/api/nodes/{entry}/transports", json={
        "transport_name": "vless-reality", "params": reality_params,
    })
    assert enabled.status_code == 201
    created = await client.post("/api/hops", json={
        "entry_node_id": entry, "leaf_node_id": far.id, "dedicated": True,
        "transport_name": a_hop_transport(),
        "entry_params": hop_side("10.45.0.1/24", "10.45.0.2/24", 51821),
        "leaf_params": hop_side("10.45.0.2/24", "10.45.0.1/24", 51822),
    })
    assert created.status_code == 201
    dedicated = created.json()["entry"]["id"]
    listener = await session.scalar(select(NodeTransport.id).where(
        NodeTransport.bound_hop_id == dedicated))
    assert listener
    page = (await client.get("/panel/")).text
    board = page.split('id="fleet"', 1)[1].split('id="overview-body"', 1)[0]
    drawing = board.split('id="inspect"', 1)[0]
    for key in (f"node-{far.id}", f"listener-{listener}", f"listener-{enabled.json()['id']}",
                f"hop-{shared}", f"hop-{dedicated}"):
        assert f"?inspect={key}#fleet-detail" in board
    for key in (f"hop-{shared}", f"hop-{dedicated}"):
        assert board.count(f'data-edge="{key}"') == 1
    assert "private &lt;exit&gt;" in board and "Private · Leaf" in board
    assert "Health down" in board and "2001:db8::23" in board
    model = await topology.read(session)
    assert model.legs[f"hop-{dedicated}"].socket == "UDP 51822"
    assert model.legs[f"hop-{shared}"].socket == "UDP 51820"
    for marker in (user["id"], "private-recipient", "777777777", reality_params["decoy_host"],
                   "10.45.0.", "private <exit>"):
        assert marker not in (drawing if marker == "private-recipient" else board)
        if marker != "private <exit>":
            assert marker not in repr(model)

    node = await client.get(f"/panel/?inspect=node-{far.id}", headers=MAP)
    detail = node.text.split('id="fleet-detail"', 1)[1]
    assert "private &lt;exit&gt;" in detail and "Health down" in detail
    assert "2001:db8::23" in detail and "UDP 51822" in detail
    assert f"inspect=hop-{dedicated}" in detail and a_hop_transport() in detail
    assert f'href="/panel/nodes#node-{far.id}"' in detail
    assert f'hx-get="/panel/nodes/{far.id}/transports"' in detail
    # PM-2: the selected private profile identifies the primary assignment.
    # No other part of the fleet fragment, including hover data, may name it.
    assert "<dt>Primary user</dt><dd>private-recipient</dd>" in detail
    assert "<dt>Access granted</dt><dd>private-recipient</dd>" in detail
    assert user["id"] not in node.text and "777777777" not in node.text

    hop = await client.get(f"/panel/?inspect=hop-{dedicated}", headers=MAP)
    detail = hop.text.split('id="fleet-detail"', 1)[1]
    assert f"inspect=listener-{listener}" in detail
    assert "UDP 51821" in detail and "UDP 51822" in detail and "pending apply" in detail
    assert "exit-1" not in detail and "private-recipient" not in hop.text
    way = await client.get(f"/panel/?inspect=listener-{listener}", headers=MAP)
    assert f"inspect=hop-{dedicated}" in way.text.split('id="fleet-detail"', 1)[1]


async def test_a_partial_hop_remains_visible_from_either_end(client, session):
    """PM-3: the ordered list and the drawing offer the same surviving records."""
    hop = await a_hop(client)
    near = await session.get(NodeTransport, hop)
    near.peer_node_transport_id = None
    await session.commit()
    page = (await client.get("/panel/")).text
    drawing = page.split("<svg", 1)[1].split("</svg>", 1)[0]
    ordered = page.split("<ol>", 1)[1].split("</ol>", 1)[0]
    for view in (ordered, drawing):
        assert "Missing entry" in view and "Missing leaf" in view and "incomplete" in view
        assert "local UDP 51820" in view
    choices = r'href="/panel/\?inspect=([^#]+)#fleet-detail"'
    drawn = set(re.findall(choices, drawing))
    assert len(drawn) == 5  # Clients, two nodes, two ends.
    # The unplaced panel is reachable through the legend and list.
    assert drawn | {"admin-service"} == set(re.findall(choices, ordered))


def test_approved_map_and_profile_use_the_same_record():
    """PM-1, PM-2, PM-3: real check time, escaped text and matching keyboard destinations."""
    from types import SimpleNamespace

    from control.app.panel.routes import TEMPLATES

    stamp = datetime.datetime(2026, 8, 1, 21, 12, 45, tzinfo=datetime.UTC)
    row = SimpleNamespace(
        node_id="one", name='A <script>', address="192.0.2.1", state="active", private=False,
        location_label="Testland", country=None, provider="Host & Co", health="up",
        checked_at=stamp, id=None,
        last_probe_at=None, probe_failed=False,
    )
    fleet = topology._assemble([row], None)
    body = TEMPLATES.get_template("panel/fleet.html").render(fleet=fleet)
    assert 'id="map"' in body and 'id="mapWorld"' in body
    assert body.index('class="symbol-legend"') < body.index('class="node-profile"')
    assert "A &lt;script&gt;" in body and "<script>" not in body
    assert "Testland" in body and "Host &amp; Co" in body
    assert "<dt>Latest check</dt><dd>2026-08-01 21:12:45 UTC</dd>" in body
    assert 'hx-post="/panel/nodes/one/probe"' in body
    assert 'hx-get="/panel/nodes/one/transports"' in body
    assert body.count('href="/panel/?inspect=node-one#fleet-detail"') == 2
    assert 'id="users"' in body and "device reports" not in body
    assert "sample" not in body.lower()


async def test_probe_updates_the_selected_profile_without_replacing_the_map(client, session):
    """PM-1: the most recent check and its result stay together across HTMX navigation."""
    result = await client.post("/panel/nodes", headers={"HX-Request": "true"}, data={
        "name": "east", "location_label": "Testland", "provider": "Cloud & Co",
        "address": "192.0.2.7",
    })
    assert result.status_code == 200
    node = await session.scalar(select(Node).where(Node.name == "east"))
    page = (await client.get("/panel/")).text
    assert "Cloud &amp; Co" in page and "<dt>Latest check</dt><dd>—</dd>" in page
    stamp = datetime.datetime(2026, 8, 1, 21, 12, 45, tzinfo=datetime.UTC)
    session.add(NodeHealth(node_id=node.id, checked_at=stamp, changed_at=stamp,
                           status=HealthStatus.UP))
    node.last_probe_at = stamp + datetime.timedelta(hours=1)
    node.last_probe_finding = "diagnostic not for the map"
    await session.commit()
    url = f"/panel/?inspect=node-{node.id}"
    headers = {"HX-Request": "true", "HX-Target": "inspect"}
    profile = (await client.get(url, headers=headers)).text
    assert 'class="node-profile"' in profile and 'id="map"' not in profile
    assert "Health down" in profile and "2026-08-01 22:12:45 UTC" in profile
    assert "diagnostic not for the map" not in profile
    restored = await client.get(url, headers={**headers, "HX-History-Restore-Request": "true"})
    assert 'id="map"' in restored.text and 'id="console-nav"' in restored.text


def test_badges_keep_protocol_and_port_without_losing_instance_names():
    """PM-1, PM-3: compact titles for sighted users, full names for inspection."""
    from types import SimpleNamespace

    from control.app.models import TransportPurpose
    from control.app.panel.routes import TEMPLATES

    def row(node, key, purpose, transport, config, port, peer=None):
        return SimpleNamespace(
            node_id=node, name=node, address="192.0.2.1", state="active", private=False,
            location_label="Testland", country=None, provider=None, health=None,
            checked_at=None, id=key,
            last_probe_at=None, probe_failed=False, transport_name=transport,
            config_name=config, purpose=purpose, port=port, peer_node_transport_id=peer,
            applied=False, enabled=True, dedicated=False, bound_hop_id=None,
        )

    rows = [
        row("a", None, None, None, None, None),
        row("b", "in", TransportPurpose.USERS, "vless-xhttp", "long-name", "443"),
        row("b", "near", TransportPurpose.RELAY_ENTRY, "amneziawg", "awg-ams", "51820", "far"),
        row("c", "far", TransportPurpose.RELAY_LEAF, "amneziawg", "awg-other", "51821", "near"),
    ]
    fleet = topology._assemble(rows, None)
    body = TEMPLATES.get_template("panel/fleet.html").render(fleet=fleet)
    assert 'class="edge-label">XHTTP · 443</text>' in body
    assert 'class="edge-label">AWG · 51821</text>' in body
    assert body.index('data-node="node-c"') < body.index('data-node="node-a"')
    drawing, detail = body.split('id="fleet-detail"')
    for name in ("vless-xhttp (long-name)", "amneziawg (awg-ams)", "awg-other"):
        assert name in drawing and name in detail
    for part in (drawing, detail):
        assert 'hx-get="/panel/hops/new?entry_node_id=b"' in part
    assert 'href="/panel/nodes/b/profile"' in detail
    assert 'href="/panel/nodes/b/edit"' in detail
    assert 'class="port"' in drawing
    assert "data-panel=" not in drawing

    fleet.panel_host = fleet.nodes["b"]
    for standalone in (False, True):
        profile = TEMPLATES.get_template("panel/fleet_detail.html").render(
            fleet=fleet, standalone=standalone,
        )
        selected = one(dom(profile), ".//*[@id='fleet-detail']")
        card = one(selected, "./section[@class='node-profile']")
        actions = one(card, ".//div[@class='row-actions']")
        assert [text_of(action) for action in actions] == [
            "show on map" if standalone else "open node page", "edit node", "probe",
            *(["enable transport"] if standalone else []), "connect hop",
        ]
        groups = one(card, "./div[@class='profile-groups']")
        assert [text_of(title) for title in groups.findall("./section/h4")] == [
            "Node", "Health", "Connections", "Configured users",
        ]
        assert [len(group.findall("dl/div")) for group in groups] == [6, 6, 2, 2]
        assert text_of(one(groups, ".//div[dt='Roles']/dd")) == "Entry + admin panel"
        assert text_of(one(groups, ".//div[dt='Listeners']/dd/a")) == "XHTTP · 443"
        hop = one(groups, ".//div[dt='Hops']/dd/a")
        assert text_of(hop) == "b → c · AWG 51821"
        for value in ("local UDP 51820", "UDP 51821", "pending apply"):
            assert value in hop.get("aria-label") and value in hop.get("title")
        details = one(selected, "./details[summary='Details']")
        assert "latest retained manual probe" in text_of(details)
        one(details, ".//a", label="manage or enable")
        one(details, ".//a", label="view users")
        enable = one(selected, ".//button", label="enable transport")
        assert enable in (actions if standalone else details.iter())
        assert enable.get("hx-get") == "/panel/transports/new?node_id=b"


async def test_profile_and_preselected_hop_use_authenticated_panel_routes(client, anonymous):
    """PM-1, PM-3: profile works as a document and a fragment. Plus only opens a form."""
    hop = await a_hop(client)
    model = (await client.get("/api/nodes")).json()
    entry = next(node["id"] for node in model if node["name"] == "entry-1")
    url = f"/panel/nodes/{entry}"
    for path in (f"{url}/profile", f"{url}/edit", f"/panel/hops/new?entry_node_id={entry}"):
        assert (await anonymous.get(path)).status_code == 303
    page = (await client.get(f"{url}/profile")).text
    assert 'id="console-nav"' in page and 'class="node-profile"' in page
    assert 'id="map"' not in page and "show on map" in page
    assert f'/?inspect=hop-{hop}' in page and 'hx-target="#inspect"' not in page
    headers = {"HX-Request": "true", "HX-Target": "main"}
    editor = (await client.get(f"{url}/edit", headers=headers)).text
    assert "<html" not in editor and f'hx-get="{url}/state"' in editor
    form = (await client.get(f"/panel/hops/new?entry_node_id={entry}")).text
    entry_select = form.split('id="hop-entry_node_id"', 1)[1].split("</select>", 1)[0]
    assert f'<option value="{entry}" selected>' in entry_select
    assert 'hx-post="/panel/hops"' in form


def test_nodes_refresh_does_not_replace_the_main_or_dialog_slots():
    """PM-1: table replacement belongs to refreshes, including after an edit."""
    from control.app.panel.routes import TEMPLATES

    table = TEMPLATES.get_template("panel/nodes_table.html").render(
        nodes=[{"id": "entry", "name": "Entry"}], health={"entry": []},
    )
    container = table.split(">", 1)[0]
    assert 'hx-swap="outerHTML"' in container
    assert table.count('hx-get="/panel/nodes/entry/profile"') == 2
    assert 'hx-get="/panel/nodes/new" hx-target="#dialog-slot"' in table
    assert "hx-swap" in re.search(r'hx-disinherit="([^"]+)"', container)[1].split()


async def test_direct_listeners_stay_on_the_map_when_a_hop_is_added(client, reality_params):
    """PM-1, PM-3: draw each configured way in when the fleet gains a relay."""
    ids = {}
    listeners = {}
    owner = (await client.post("/api/users", json={"nickname": "private listener owner"})).json()
    for port, name in enumerate(("gateway", "ams", "fra"), 8443):
        data = {"name": name, "address": f"{name}.test", "location_label": name}
        created = await client.post("/api/nodes", json=data)
        assert created.status_code == 201
        node_id = ids[name] = created.json()["id"]
        if name == "fra":
            assigned = await client.post(f"/panel/nodes/{node_id}/owner",
                                         data={"owner": owner["id"]})
            assert assigned.status_code == 200
        enabled = await client.post(f"/api/nodes/{node_id}/transports", json={
            "transport_name": "vless-reality", "params": {**reality_params, "port": port},
        })
        assert enabled.status_code == 201
        listeners[name] = enabled.json()["id"]

    def edges(page):
        return set(re.findall(r'data-edge="([^"]+)"', page))

    direct = (await client.get("/panel/")).text
    listener_edges = {f"listener-{key}" for key in listeners.values()}
    assert edges(direct) == listener_edges
    url = f"/panel/nodes/{ids['gateway']}/edit"
    editor = (await client.get(url)).text
    version = re.search(r'name="version" value="([^"]+)"', editor)[1]
    fields = {"version": version, "name": "gateway", "location_label": "gateway"}
    assert "nodes-changed" in (await client.post(
        url, data={**fields, "role": "Entry"}
    )).headers["HX-Trigger"]
    with_entry = (await client.get("/panel/")).text
    assert edges(with_entry) == listener_edges
    assert f'data-connect="node-{ids["gateway"]}"' in with_entry

    editor = (await client.get(url)).text
    fields["version"] = re.search(r'name="version" value="([^"]+)"', editor)[1]
    assert (await client.post(url, data={**fields, "role": "Leaf"})).status_code == 200
    hop = await client.post("/api/hops", json={
        "entry_node_id": ids["gateway"], "leaf_node_id": ids["ams"],
        "transport_name": a_hop_transport(),
        "entry_params": hop_side("10.44.0.1/24", "10.44.0.2/24"),
        "leaf_params": hop_side("10.44.0.2/24", "10.44.0.1/24"),
    })
    assert hop.status_code == 201, hop.text
    page = (await client.get("/panel/")).text
    assert edges(page) == listener_edges | {f"hop-{hop.json()['entry']['id']}"}
    private_listener = f"listener-{listeners['fra']}"
    assert f'data-edge="{private_listener}"' in page
    assert f'data-to="node-{ids["fra"]}"' in page
    editor = (await client.get(url)).text
    assert "The connected hops determine this role" in editor
    fields["version"] = re.search(r'name="version" value="([^"]+)"', editor)[1]
    assert (await client.post(url, data={**fields, "role": "Leaf"})).status_code == 422

    transports = (await client.get("/panel/transports")).text
    for name, listener in listeners.items():
        key = f"listener-{listener}"
        assert f"?inspect={key}#fleet-detail" in page.split("Named nodes and legs")[1]
        profile = (await client.get(f"/panel/nodes/{ids[name]}/profile")).text
        assert f"?inspect={key}#fleet-detail" in profile
        assert f"/panel/transports/{listener}/withdraw" in transports
        assert f"?inspect={key}#fleet-detail" in transports
        detail = (await client.get(f"/panel/?inspect={key}", headers=MAP)).text
        assert f"{name}.test" in detail.split('id="fleet-detail"')[1]


async def _fleet_with_people(client):
    """Two public nodes, one private to its owner, and a user of each kind."""
    people = {
        name: (await client.post("/api/users", json={"nickname": name})).json()["id"]
        for name in ("amber-owner", "basil <b>", "cedar-revoked")
    }
    ids = {}
    for name in ("alpha", "beta", "hidden"):
        created = await client.post("/api/nodes", json={
            "name": name, "address": f"{name}.test", "location_label": name,
        })
        assert created.status_code == 201
        ids[name] = created.json()["id"]
    assert (await client.post(f"/panel/nodes/{ids['hidden']}/owner",
                              data={"owner": people["amber-owner"]})).status_code == 200
    assert (await client.post(f"/api/users/{people['cedar-revoked']}/revoke")).status_code == 200
    return people, ids


def _lines(page):
    return set(re.findall(r'data-access="user-([^"]+)" data-to="node-([^"]+)"', page))


async def test_users_are_named_on_the_map_only_while_asked_for(client, anonymous):
    """PM-8: off by default, one icon per active user when on, and off again without names."""
    people, _ = await _fleet_with_people(client)
    for headers, url in (({}, "/panel/"), (MAP, "/panel/"), ({}, "/panel/?users=on")):
        page = (await client.get(url, headers=headers)).text
        board = page.split('id="fleet"', 1)[-1].split('id="inspect"', 1)[0]
        assert 'data-node="clients"' in board and "data-person" not in board
        assert "amber-owner" not in board and "basil" not in board
        assert "checked" not in one(dom(board), ".//input[@id='users']").attrib
    assert (await anonymous.get("/panel/?users=on", headers=MAP)).status_code == 303

    on = (await client.get("/panel/?users=on", headers=MAP)).text
    assert set(re.findall(r'data-node="user-([^"]+)"', on)) == {
        people["amber-owner"], people["basil <b>"],
    }
    assert "basil &lt;b&gt;" in on and "<b>" not in on.split("<svg", 1)[1].split("</svg>", 1)[0]
    assert "cedar-revoked" not in on
    assert 'data-node="clients"' not in on and "?inspect=clients" not in on
    assert "checked" in one(dom(on), ".//input[@id='users']").attrib
    restored = await client.get("/panel/?users=on", headers={
        **MAP, "HX-History-Restore-Request": "true",
    })
    assert "data-person" not in restored.text


async def test_access_lines_agree_with_node_details(client, session):
    """PM-9: drafts and private nodes included. A user with no access has no lines."""
    people, ids = await _fleet_with_people(client)
    page = (await client.get("/panel/?users=on", headers=MAP)).text
    lines = _lines(page)
    assert (people["amber-owner"], ids["hidden"]) in lines
    assert (people["basil <b>"], ids["hidden"]) not in lines
    for node in ids.values():
        detail = (await client.get(f"/panel/?inspect=node-{node}", headers=MAP)).text
        granted = detail.split("<dt>Access granted</dt><dd>", 1)[1].split("</dd>", 1)[0]
        named = {name for name, key in people.items()
                 if name.replace("<", "&lt;").replace(">", "&gt;") in granted}
        assert named == {name for name, key in people.items() if (key, node) in lines}

    user = await session.get(User, people["basil <b>"])
    user.all_public = False
    await session.commit()
    page = (await client.get("/panel/?users=on", headers=MAP)).text
    assert f'data-node="user-{user.id}"' in page
    assert not {line for line in _lines(page) if line[0] == user.id}
    assert "may use no nodes" in page


async def test_the_map_says_what_a_line_means_and_shows_no_activity(client):
    """PM-10: configured access, never presence. PM-12: the list carries the same access."""
    people, ids = await _fleet_with_people(client)
    page = (await client.get("/panel/?users=on", headers=MAP)).text
    assert "Lines show configured access, not routes or connections." in page
    for word in ("online", "last seen", "device report", "traffic"):
        assert word not in page.lower()
    assert "<summary>Users, nodes and legs</summary>" in page
    ordered = page.split("<ol>", 1)[1].split("</ol>", 1)[0]
    row = next(item for item in ordered.split("<li>") if "amber-owner" in item)
    assert f"?inspect=user-{people['amber-owner']}" in row
    assert all(name in row for name in ids)
    assert "hidden" not in next(item for item in ordered.split("<li>") if "basil" in item)


async def test_selecting_a_user_lists_their_nodes_and_stays_out_of_the_address(client):
    """PM-11: details name the nodes. PM-8: leaving the view closes the user."""
    people, ids = await _fleet_with_people(client)
    key = f"user-{people['amber-owner']}"
    inspect = {"HX-Request": "true", "HX-Target": "inspect"}
    shown = await client.get(f"/panel/?inspect={key}&users=on", headers=inspect)
    assert f'value="{key}"' in shown.text and "May use:" in shown.text
    assert set(re.findall(r"\?inspect=node-([^#\"]+)#", shown.text)) == set(ids.values())
    assert shown.headers["HX-Replace-Url"] == "/panel/?inspect=none"
    node = await client.get(f"/panel/?inspect=node-{ids['beta']}&users=on", headers=inspect)
    assert node.headers["HX-Replace-Url"] == f"/panel/?inspect=node-{ids['beta']}"
    revoked = f"user-{people['cedar-revoked']}"
    gone = await client.get(f"/panel/?inspect={revoked}&users=on", headers=inspect)
    assert "no longer configured" in gone.text and people["cedar-revoked"] not in gone.text

    off = (await client.get(f"/panel/?inspect={key}", headers=MAP)).text
    assert "amber-owner" not in off and "no longer configured" not in off
    assert 'id="fleet-detail"' not in off
    clients = (await client.get("/panel/?inspect=clients&users=on", headers=MAP)).text
    assert 'id="fleet-detail"' not in clients


async def test_a_map_without_active_users_keeps_its_machines(client):
    """PM-8: say so, rather than leave an unexplained gap. A refresh keeps the choice."""
    await _fleet_with_people(client)
    for user in (await client.get("/api/users")).json():
        await client.post(f"/api/users/{user['id']}/revoke")
    page = (await client.get("/panel/?users=on", headers=MAP)).text
    assert "No active users" in page and page.count('data-node="node-') == 3
    assert "data-person" not in page and 'data-node="clients"' not in page
    shell = (await client.get("/panel/")).text
    assert one(dom(page), ".//*[@id='users']").get("hx-target") == "#fleet"
    assert 'hx-include="#fleet-selection, #users"' in shell
