"""One person owns multiple independently revocable links.

WHAT: manage links through the deployed operator surfaces and fetch their URLs.
WHY: the user remains one inventory row while each device has its own access.
HOW: real HTTP and database; this scenario does not assert tunnel connectivity.
"""

import uuid

from .test_the_owner_issues_and_revokes_access import OPERATOR


async def test_a_user_has_many_links(client):
    assert (await client.post("/panel/login", data=OPERATOR)).status_code == 303
    name = f"multi-link-{uuid.uuid4().hex[:8]}"
    created = await client.post("/api/users", json={"nickname": name})
    assert created.status_code == 201, created.text
    assert created.json()["effective_link_limit"] == 15
    user_id = created.json()["id"]
    path = f"/api/users/{user_id}"
    try:
        assert (await client.patch(path, json={"link_limit": 2})).status_code == 200
        first = (await client.get(f"{path}/links")).json()[0]
        second = await client.post(f"{path}/links", json={"label": "laptop"})
        assert second.status_code == 201, second.text
        second = second.json()
        assert first["url"] != second["url"]
        assert (await client.post(f"{path}/links", json={"label": "third"})).status_code == 409
        panel = await client.get(f"/panel/users/{user_id}/links")
        assert panel.status_code == 200
        assert "2 / 2" in panel.text and "laptop" in panel.text
        assert first["url"] not in panel.text and second["url"] not in panel.text
        legacy = (await client.get(f"{path}/subscription")).json()
        assert legacy["url"] == first["url"]
        # Fetch through this test client's actual base URL, regardless of how the
        # deployment formats a URL it hands to a device.
        first_path = "/sub/" + first["url"].split("/sub/", 1)[1]
        second_path = "/sub/" + second["url"].split("/sub/", 1)[1]
        assert (await client.get(first_path)).status_code == 200
        assert (await client.get(second_path)).status_code == 200
        revoked = await client.post(f"{path}/links/{first['id']}/revoke")
        assert revoked.status_code == 200
        assert (await client.get(first_path)).status_code == 404
        assert (await client.get(second_path)).status_code == 200
    finally:
        withdrawn = await client.post(f"{path}/revoke")
        assert withdrawn.status_code == 200
    assert (await client.get(second_path)).status_code == 404
    assert withdrawn.json()["complete"] is False
    assert "earlier link withdrawals" in withdrawn.json()["summary"]
