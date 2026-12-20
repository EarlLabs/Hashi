"""Production panel table contracts.

WHAT: primary headings, columns and real listener placement.
WHY:  secondary tables and the image catalog must not replace fleet data.
HOW:  render the real screen includes and check the first table separately.
"""

import re
from types import SimpleNamespace

import pytest

from control.app.panel.routes import TEMPLATES
from control.app.services.topology import Fleet, Leg, Station


@pytest.mark.parametrize(("tab", "heading", "columns"), [
    ("users", "Users · 0", ["Name", "Presence", "Reported route", "Node access", "Links", ""]),
    ("nodes", "Fleet · 0", ["Node", "Provider", "Access", ""]),
    ("hops", "Connections · 0", ["Entry → leaf", "Transport", ""]),
    ("routing", "Routing rules", ["Destination", "Route", ""]),
    ("transports", "Listeners", ["Node", "Protocol", "State", ""]),
    ("keys", "Node configurations", ["Node", "Revision", ""]),
    ("audit", "Recent changes", ["Event", ""]),
    ("settings", "Preferences", ["Setting", "Current value", ""]),
])
def test_primary_table_even_on_an_empty_fleet(tab, heading, columns):
    """PM-3, PM-6: keyboard users get named columns before any details."""
    body = TEMPLATES.get_template(f"panel/screens/{tab}.html").render(
        configuration=[], routing=SimpleNamespace(), configurations={},
        fleet=Fleet({}, {}, 0, False, None, None, False),
    )
    assert f">{heading}</h3>" in body
    assert re.findall(r"<th\b[^>]*>(.*?)</th>", body.split("</thead>")[0]) == columns


def test_listener_uses_placement_and_its_own_actions():
    """PM-1: the listener's id and port come from the selected transport placement."""
    node = Station("n", "A & B", "", "draft", False, "unknown", None, None, "", "")
    node.ways = [
        Leg("one", False, False, None, "n", "test", "TEST", "TCP 9001", "enabled", "9001"),
        Leg("two", False, False, None, "n", "test", "TEST", "TCP 9002", "disabled", "9002"),
    ]
    body = TEMPLATES.get_template("panel/screens/transports.html").render(
        fleet=Fleet({"n": node}, {}, 0, False, None, None, False),
        transports=[{"name": "catalog-only"}],
    )
    primary, rest = body.split("</table>", 1)
    assert "catalog-only" in rest and "catalog-only" not in primary
    assert "A &amp; B" in primary and "9001" in primary and "9002" in primary
    assert 'hx-get="/panel/transports/one/withdraw"' in primary
    assert 'hx-post="/panel/transports/two/offer"' in primary
    assert 'hx-get="/panel/nodes/n/transports"' in body


async def test_change_route_keeps_destination_and_refuses_a_duplicate(client, anonymous):
    """The rule editor moves one destination, preserving both lists on conflict."""
    path = "/panel/routing/entries"
    value = "example.test"
    assert (await client.post(path, data={"which": "always", "value": value})).status_code == 200
    body = (await client.get("/panel/routing/body")).text
    edit = re.search(r'hx-get="(/panel/routing/entries/[^"]+/edit)"', body)[1]
    assert (await anonymous.get(edit)).status_code == 303
    assert (await anonymous.post(edit, data={"which": "never"})).status_code == 303
    assert value in (await client.get(edit)).text
    changed = await client.post(edit, data={"which": "never"})
    assert changed.headers["HX-Trigger"] == "routing-changed"
    assert ">Tunnel</span>" in (await client.get("/panel/routing/body")).text
    assert (await client.post(path, data={"which": "always", "value": value})).status_code == 200
    refused = await client.post(edit, data={"which": "always"})
    assert refused.status_code == 422 and "already on" in refused.text
    assert (await client.get("/panel/routing/body")).text.count(value) == 2


async def test_transport_picker_places_another_listener_on_the_selected_node(
    client, anonymous, session, reality_params
):
    """PM-1, PM-7: either opener leads straight to placement, including on a busy node."""
    from sqlalchemy import select

    from control.app.models import NodeTransport
    from control.app.services import transports

    page = (await client.get("/panel/transports")).text
    path = re.search(r'hx-get="([^"]+)" hx-target="#dialog-slot">enable transport', page)[1]
    assert (await anonymous.get(path)).status_code == 303
    assert (await anonymous.post(path)).status_code == 303
    empty = (await client.get(path)).text
    assert 'hx-get="/panel/nodes/new"' in empty and 'type="submit"' not in empty

    ids = []
    for name in ("west", "east"):
        created = await client.post("/api/nodes", json={
            "name": name, "address": f"{name}.test", "location_label": name,
        })
        ids.append(created.json()["id"])
    other, chosen = ids
    protocol = "vless-reality"
    enabled = await client.post(f"/api/nodes/{chosen}/transports", json={
        "transport_name": protocol, "params": reality_params,
    })
    assert enabled.status_code == 201
    profile = (await client.get(f"/panel/nodes/{chosen}/profile")).text
    opener = re.search(r'hx-get="([^"]+)"\s+hx-target="#dialog-slot">enable transport', profile)[1]
    dialog = (await client.get(opener)).text
    assert re.findall(r'<label for="[^"]+">([^<]+)</label>', dialog)[:3] == [
        "Node", "Protocol", "Port",
    ]
    assert f'value="{chosen}" selected>east' in dialog
    assert f'value="{other}">west' in dialog
    assert 'aria-label="Close dialog"' in dialog
    groups = re.findall(r'data-transport-group="([^"]+)"', dialog)
    assert groups == transports.offerable_transports()
    assert dialog.count('name="port"') == 1
    assert 'name="vless-reality-port"' not in dialog
    assert re.search(r'name="port"[^>]+required value=""', dialog)
    action = re.search(r'hx-post="([^"]+)"', dialog)[1]
    data = {"node_id": chosen, "transport_name": protocol, "port": str(reality_params["port"]),
            "vless-reality-decoy_host": reality_params["decoy_host"],
            "vless-reality-server_names": ",".join(reality_params["server_names"])}
    headers = {"HX-Request": "true"}
    collision = await client.post(action, data=data, headers=headers)
    assert collision.status_code == 422 and 'role="alert"' in collision.text
    assert f'value="{chosen}" selected' in collision.text
    assert f'value="{protocol}" selected' in collision.text
    assert 'value="www.example.com"' in collision.text
    assert 'value="8443"' in collision.text
    data["port"] = "9443"
    invalid = await client.post(action, data={**data, "vless-reality-decoy_port": "70000"},
                                headers=headers)
    assert invalid.status_code == 422
    assert 'id="enable-vless-reality-decoy_port-error"' in invalid.text
    saved = await client.post(action, data=data, headers=headers)
    assert saved.status_code == 200 and "apply the node" in saved.text
    assert "nodes-changed" in saved.headers["HX-Trigger"]
    rows = (await session.scalars(select(NodeTransport))).unique().all()
    assert {(row.node_id, row.params["port"]) for row in rows} == {(chosen, 8443), (chosen, 9443)}
    assert len({row.config_name for row in rows}) == 2
    assert all(row.applied_at is None for row in rows)


async def test_picker_preserves_pool_validation(client):
    """PM-7: the compact form must submit the selected protocol's pool separately."""
    from control.app.services import addresses

    from .test_every_user_holds_their_own_address import OFFERED_POOL_TRANSPORTS, enable_form

    created = await client.post("/api/nodes", json={
        "name": "west", "address": "west.test", "location_label": "west",
    })
    name = OFFERED_POOL_TRANSPORTS[0]
    form = enable_form(name, pool_size="bad")
    form["node_id"] = created.json()["id"]
    form["port"] = form.pop(f"{name}-port")
    response = await client.post("/panel/transports/new", data=form, headers={"HX-Request": "true"})
    assert response.status_code == 422
    assert f'id="enable-{name}-{addresses.POOL_BOX}-error"' in response.text
    assert f'value="{name}" selected' in response.text
