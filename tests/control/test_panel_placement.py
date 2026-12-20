"""WHAT: Operator-declared Admin panel placement on Overview.
WHY: A registered entry alone says nothing about where the panel runs.
HOW: Render the selection directly and exercise the authenticated picker across logins.
"""

import re
from types import SimpleNamespace

from control.app.models import Node
from control.app.panel.routes import TEMPLATES
from control.app.services import topology

from .conftest import OPERATOR_PASSWORD, OPERATOR_USERNAME

MAP = {"HX-Request": "true", "HX-Target": "fleet"}
PROFILE = "/panel/?inspect=admin-service"
SAVE = "/panel/overview/panel-host"


def render(fleet):
    return TEMPLATES.get_template("panel/fleet.html").render(fleet=fleet)


def test_pm_3_panel_setup_is_reachable_even_before_registration():
    board = render(topology._assemble([], "admin-service"))
    legend = board.split('class="symbol-legend"')[1].split("</div>")[0]
    ordered = board.split("<ol>")[1].split("</ol>")[0]
    for view in (legend, ordered):
        assert 'data-selection="admin-service"' in view and "Admin panel" in view
    assert "Not declared" in board and "Admin panel host" in board
    assert "no longer configured" not in board and "open host" not in board
    assert 'data-panel=' not in board and 'data-node="admin-service"' not in board


def test_pm_1_panel_badge_and_separate_host_use_only_declared_data():
    row = SimpleNamespace(
        node_id="one", name="A <router>", address="gateway.test", state="active", private=False,
        declared_role="Entry", location_label="Testland", country=None, provider="Host & Co",
        health="up", checked_at=None, id=None, last_probe_at=None, probe_failed=False,
    )
    fleet = topology._assemble([row], "admin-service")
    board = render(fleet)
    assert 'data-panel=' not in board and "Not declared" in board
    fleet.panel_host = fleet.nodes["one"]
    board = render(fleet)
    assert 'data-node="node-one"' in board and 'data-connect="node-one"' in board
    assert 'data-attached="node-one"' in board and board.count('data-panel="true"') == 1
    assert 'transform="translate(30,-29)"' in board and 'scale(.48) translate(0,6)' in board
    detail = board.split('id="fleet-detail"')[1]
    assert "open host" in detail and "?inspect=node-one" in detail
    assert "A &lt;router&gt;" in detail and "Host &amp; Co" in detail
    assert "gateway.test" in detail and "Host health" in detail and "/probe" not in detail
    fleet.panel_host = None
    fleet.panel_separate = True
    board = render(fleet)
    assert 'data-node="admin-service"' in board and 'data-panel=' not in board
    assert '2 hosts' in board
    detail = board.split('id="fleet-detail"')[1]
    assert "Separate host" in detail and "open host" not in detail
    for field in ("Machine", "Address", "Host health", "Provider", "Country"):
        assert f"<dt>{field}" not in detail


async def test_pm_2_panel_placement_survives_login_and_rejects_unknown_hosts(
    client, anonymous, session,
):
    assert (await anonymous.post(SAVE, data={"host": "separate"})).status_code == 303
    gateway = Node(name="gateway", address="gateway.test", location_label="Here",
                   declared_role="Entry")
    other = Node(name="other", address="other.test", location_label="There")
    session.add_all([gateway, other])
    await session.commit()
    page = (await client.get(PROFILE, headers=MAP)).text
    assert 'data-panel=' not in page
    token = re.search(r'name="csrf_token" value="([^"]+)"', page)[1]
    assert (await client.post(SAVE, data={"host": gateway.id})).status_code == 403

    async def choose(host):
        return await client.post(SAVE, headers=MAP, data={"host": host, "csrf_token": token})

    response = await choose(other.id)
    assert response.status_code == 200 and f'data-attached="node-{other.id}"' in response.text
    assert (await choose("gone")).status_code == 422
    await anonymous.post("/panel/login", data={
        "username": OPERATOR_USERNAME, "password": OPERATOR_PASSWORD,
    })
    restored = (await anonymous.get(PROFILE, headers=MAP)).text
    assert f'data-attached="node-{other.id}"' in restored and "other.test" in restored
    for node in (gateway, other):
        for path in (f"/panel/?inspect=node-{node.id}", f"/panel/nodes/{node.id}/profile"):
            detail = (await anonymous.get(path, headers=MAP)).text
            roles = re.search(r"<dt>Roles</dt><dd>([^<]+)</dd>", detail)[1]
            assert (" + admin panel" in roles) == (node.id == other.id)
    assert 'data-node="admin-service"' in (await choose("separate")).text
    profile = await anonymous.get(f"/panel/nodes/{other.id}/profile")
    assert " + admin panel" not in profile.text
    assert "Not declared" in (await choose("unset")).text
