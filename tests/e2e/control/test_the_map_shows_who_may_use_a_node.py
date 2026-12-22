"""PM-8, PM-9 and PM-11 through the deployed operator panel.

WHAT: turn on users, read one person's access, change it and read the map again.
WHY:  the map and the access editor are separate screens over one configuration.
      A person who loses a node must lose its line, or the diagram misleads.
HOW:  request the map the way its checkbox does. The nodes are drafts without an SSH
      key or a listener, so saving access never contacts a host.
"""

import re
import uuid

from tests.control._panel_dom import dom, one

from .test_panel_node_and_link_walk import HX, hidden
from .test_the_owner_issues_and_revokes_access import OPERATOR

MAP = {"HX-Request": "true", "HX-Target": "fleet"}


async def the_map(client, users=True):
    page = await client.get("/panel/", headers=MAP, params={"users": "on"} if users else {})
    assert page.status_code == 200
    # Node details name people whatever the checkbox says. Judge only the map and list.
    return page.text.split('id="inspect"', 1)[0]


def lines(board, user_id):
    return set(re.findall(rf'data-access="user-{user_id}" data-to="node-([^"]+)"', board))


async def test_the_map_follows_a_change_of_access(client):
    """PM-8, PM-9, PM-11: names on request only, and lines that match the saved access."""
    assert (await client.post("/panel/login", data=OPERATOR)).status_code == 303
    suffix = uuid.uuid4().hex[:8]
    ids = {}
    for name in ("open", "own"):
        created = await client.post("/api/nodes", json={
            "name": f"map-{name}-{suffix}", "address": f"{name}-{suffix}.test",
            "location_label": "West",
        })
        assert created.status_code == 201
        ids[name] = created.json()["id"]
    people = {}
    for name in ("holder", "guest"):
        created = await client.post("/api/users", json={"nickname": f"map-{name}-{suffix}"})
        assert created.status_code == 201
        people[name] = created.json()["id"]
    owned = await client.post(f"/panel/nodes/{ids['own']}/owner", data={"owner": people["holder"]})
    assert owned.status_code == 200

    off = await the_map(client, users=False)
    assert suffix in off and f"map-holder-{suffix}" not in off and f"map-guest-{suffix}" not in off
    on = await the_map(client)
    assert f"map-holder-{suffix}" in on and f"map-guest-{suffix}" in on
    assert set(ids.values()) <= lines(on, people["holder"])
    assert ids["open"] in lines(on, people["guest"])
    assert ids["own"] not in lines(on, people["guest"])

    path = f"/panel/users/{people['guest']}/access"
    editor = await client.get(path, headers=HX)
    form = one(dom(editor.text), f".//form[@hx-post='{path}']")
    saved = await client.post(path, headers=HX, data={
        "csrf_token": hidden(form, "csrf_token"), "private_ids": ids["own"],
    })
    assert saved.status_code == 200
    assert lines(await the_map(client), people["guest"]) == {ids["own"]}
    picked = await client.get("/panel/", headers={**HX, "HX-Target": "inspect"},
                              params={"users": "on", "inspect": f"user-{people['guest']}"})
    assert f"map-own-{suffix}" in picked.text and f"map-open-{suffix}" not in picked.text

    revoked = await client.post(f"/api/users/{people['guest']}/revoke")
    assert revoked.status_code == 200
    assert f"map-guest-{suffix}" not in await the_map(client)
