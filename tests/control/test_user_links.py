"""Independent links belonging to one user.

WHAT: limits, delivery isolation and revocation through the operator API.
WHY: a second URL must neither reuse a device identity nor evade the user's limit.
HOW: real PostgreSQL and rendering; node I/O uses the existing accepting-node fixture.
"""

import asyncio
import base64
import re

import pytest
from sqlalchemy import delete, select, update

from control.app.models import Credential


async def _submit_limit(client, url, *, data, htmx=True):
    screen = url.removesuffix("/link-limit")
    if screen != "/panel/settings":
        screen += "/links"
    page = await client.get(screen)
    token = re.search(r'name="csrf_token" value="([^"]+)"', page.text)[1]
    return await client.post(url, data={**data, "csrf_token": token},
                             headers={"HX-Request": "true"} if htmx else {})


async def test_default_limit_and_revocation_free_a_slot_ll_8(client):
    """LL-8: capacity refuses new links until revocation frees a slot."""
    user = (await client.post("/api/users", json={"nickname": "alice"})).json()
    path = f"/api/users/{user['id']}/links"
    response = await client.get(path)
    assert response.status_code == 200
    assert user["effective_link_limit"] == 15
    assert len(response.json()) == 1
    first = response.json()[0]
    for number in range(2, 16):
        response = await client.post(path, json={"label": f"device {number}"})
        assert response.status_code == 201, response.text
    assert (await client.post(path, json={"label": "too many"})).status_code == 409
    response = await client.post(f"{path}/{first['id']}/revoke")
    assert response.status_code == 200
    assert response.json()["complete"] is True
    assert (await client.get(first["url"])).status_code == 404
    assert (await client.post(path, json={"label": "replacement"})).status_code == 201
    links = (await client.get(path)).json()
    assert sum(link["revoked_at"] is None for link in links) == 15


async def test_limit_override_and_concurrent_creation_ll_7(client, session):
    """LL-7: serialize competing admissions at the saved limit."""
    from control.app.models.user import LinkDefault

    await session.execute(update(LinkDefault).values(link_limit=2))
    await session.commit()
    user = (await client.post("/api/users", json={"nickname": "alice"})).json()
    path = f"/api/users/{user['id']}"
    assert user["effective_link_limit"] == 2
    responses = await asyncio.gather(
        *(client.post(f"{path}/links", json={"label": f"device {number}"}) for number in range(4))
    )
    assert sorted(response.status_code for response in responses) == [201, 409, 409, 409]
    assert (await client.patch(path, json={"link_limit": 1})).status_code == 200
    assert (await client.post(f"{path}/links", json={"label": "blocked"})).status_code == 409
    assert (await client.patch(path, json={"link_limit": 0})).status_code == 422
    assert (await client.patch(path, json={"link_limit": 2**31})).status_code == 422
    assert (await client.patch(path, json={"link_limit": 3})).status_code == 200
    assert (await client.post(f"{path}/links", json={"label": "third"})).status_code == 201
    assert (await client.patch(path, json={"link_limit": None})).status_code == 200
    assert (await client.post(f"{path}/links", json={"label": "blocked"})).status_code == 409


@pytest.mark.parametrize("_rules", [None], ids=["RR-1"])
async def test_links_have_separate_credentials_and_user_revokes_them_all(
    client, session, accepting_nodes, reality_params, _rules
):
    from .test_adding_a_user_reaches_the_nodes import a_serving_node

    await a_serving_node(client, reality_params, name="entry", address="192.0.2.71")
    user = (await client.post("/api/users", json={"nickname": "alice"})).json()
    path = f"/api/users/{user['id']}/links"
    first = (await client.get(path)).json()[0]
    response = await client.post(path, json={"label": "laptop"})
    assert response.status_code == 201, response.text
    second = response.json()
    assert second["complete"] is True
    assert len(second["nodes_updated"]) == 1
    documents = [
        base64.b64decode((await client.get(link["url"])).text).decode() for link in (first, second)
    ]
    credentials = list(
        (await session.scalars(select(Credential).where(Credential.user_id == user["id"]))).unique()
    )
    assert len(credentials) == 2
    assert credentials[0].subject != credentials[1].subject
    for link, document in zip((first, second), documents, strict=True):
        # RR-1: the same user's sibling links still have disjoint device identities.
        for variant in ("v2box-plain", "v2box-rules"):
            payload = await client.get(link["url"], params={"format": variant})
            for credential in credentials:
                assert (credential.subject in payload.text) == (
                    credential.subscription_id == link["id"]
                )
        for credential in credentials:
            assert (credential.subject in document) == (credential.subscription_id == link["id"])
    assert (await client.post(f"{path}/{first['id']}/revoke")).status_code == 200
    assert (await client.get(first["url"])).status_code == 404
    assert base64.b64decode((await client.get(second["url"])).text).decode() == documents[1]
    assert (await client.post(f"/api/users/{user['id']}/revoke")).status_code == 200
    assert (await client.get(second["url"])).status_code == 404
    assert (await client.post(path, json={"label": "forbidden"})).status_code == 409


@pytest.mark.parametrize("method,suffix", [("get", ""), ("post", ""), ("post", "/x/revoke")])
async def test_link_management_requires_operator(anonymous, method, suffix):
    response = await getattr(anonymous, method)(f"/api/users/unknown/links{suffix}")
    assert response.status_code == 401


async def test_panel_manages_links_without_exposing_urls_in_inventory(client):
    user = (await client.post("/api/users", json={"nickname": "alice"})).json()
    path = f"/panel/users/{user['id']}"
    api_path = f"/api/users/{user['id']}/links"
    first = (await client.get(api_path)).json()[0]
    page = await client.get(f"{path}/links")
    assert page.status_code == 200
    assert "1 / 15" in page.text
    assert first["url"] not in page.text
    response = await client.post(f"{path}/links", data={"label": "<phone>"})
    assert response.status_code == 200, response.text
    assert "&lt;phone&gt;" in response.text
    assert "users-changed" in response.headers["HX-Trigger"]
    for value in ("1", "4"):
        saved = await _submit_limit(client, f"{path}/link-limit", data={"link_limit": value})
        assert saved.status_code == 200
    second = (await client.get(api_path)).json()[1]
    page = await client.get(f"{path}/subscription", params={"link_id": second["id"]})
    assert second["url"] in page.text
    assert first["url"] not in page.text
    confirm = await client.get(f"{path}/links/{second['id']}/revoke")
    assert confirm.status_code == 200
    assert "Their other links keep working" in confirm.text
    response = await client.post(f"{path}/links/{second['id']}/revoke")
    assert response.status_code == 200
    assert (await client.get(second["url"])).status_code == 404


async def test_link_ids_cannot_be_used_under_another_user(client):
    alice = (await client.post("/api/users", json={"nickname": "alice"})).json()
    bob = (await client.post("/api/users", json={"nickname": "bob"})).json()
    link = (await client.get(f"/api/users/{alice['id']}/links")).json()[0]
    response = await client.post(f"/api/users/{bob['id']}/links/{link['id']}/revoke")
    assert response.status_code == 404
    response = await client.get(
        f"/panel/users/{bob['id']}/subscription", params={"link_id": link["id"]}
    )
    assert response.status_code == 404
    assert (await client.get(link["url"])).status_code == 200


async def test_wireguard_links_have_separate_addresses_and_a_pool_counts_links(
    client, session, accepting_nodes, nothing_retired
):
    import io
    import zipfile

    from control.app.models import NodeTransport, Subscription
    from control.app.services import delivery, nodes
    from edge.registry import SubscriptionFormat

    from .conftest import GENERATED_SSH_KEY
    from .test_every_user_holds_their_own_address import params_for

    node = (
        await client.post(
            "/api/nodes",
            json={
                "name": "entry",
                "address": "first.example.test",
                "location_label": "Testland",
                "ssh_private_key": GENERATED_SSH_KEY,
            },
        )
    ).json()
    response = await client.post(
        f"/api/nodes/{node['id']}/transports",
        json={
            "transport_name": "wireguard",
            "params": params_for(
                "wireguard", tunnel_address="10.70.0.1/24", peer_tunnel_address="10.70.0.2/32"
            ),
            "pool_size": 2,
        },
    )
    assert response.status_code == 201, response.text
    row_id = response.json()["id"]
    user = (await client.post("/api/users", json={"nickname": "alice"})).json()
    path = f"/api/users/{user['id']}/links"
    assert (await client.post(path, json={"label": "laptop"})).status_code == 201
    # Applying a new node grants every existing link, not just one per person.
    response = await client.post(f"/api/nodes/{node['id']}/apply")
    assert response.status_code == 200, response.text
    issued = (await client.get(path)).json()
    credentials = list((await session.scalars(select(Credential))).unique())
    assert len({credential.tunnel_address for credential in credentials}) == 2
    assert len({credential.subject for credential in credentials}) == 2
    archives = []
    for link in issued:
        fetched = await client.get(link["config_file_url"])
        assert fetched.status_code == 200
        archive = zipfile.ZipFile(io.BytesIO(fetched.content))
        archives.append(archive.read(archive.namelist()[0]))
    assert archives[0] != archives[1]
    # Host delivery must carry the same per-link documents as central delivery.
    row = await session.get(NodeTransport, row_id)
    material = await delivery.artifacts_for_node(
        session, await nodes.get_node(session, node["id"]), [row]
    )
    for link in issued:
        stored = await session.get(Subscription, link["id"])
        artifact = next(
            item
            for item in material
            if item.name == delivery.artifact_name(node["id"], stored.token)
            and item.shape == SubscriptionFormat.CLIENT_CONFIG_FILE
        )
        assert artifact.content == (await client.get(link["config_file_url"])).content
    assert (await client.post(path, json={"label": "third"})).status_code == 409
    assert len((await client.get(path)).json()) == 2
    assert (await client.post(f"{path}/{issued[0]['id']}/revoke")).json()["complete"] is True
    assert (await client.post(path, json={"label": "replacement"})).status_code == 201
    retained = await client.get(issued[1]["config_file_url"])
    archive = zipfile.ZipFile(io.BytesIO(retained.content))
    assert archive.read(archive.namelist()[0]) == archives[1]


async def test_concurrent_link_creation_and_user_revocation_leave_no_access(client, session):
    user = (await client.post("/api/users", json={"nickname": "alice"})).json()
    path = f"/api/users/{user['id']}"
    created, revoked = await asyncio.gather(
        client.post(f"{path}/links", json={"label": "racing device"}),
        client.post(f"{path}/revoke"),
    )
    assert created.status_code in {201, 409}, created.text
    assert revoked.status_code == 200
    issued = (await client.get(f"{path}/links")).json()
    assert all(link["revoked_at"] is not None and link["url"] is None for link in issued)
    assert not list(await session.scalars(select(Credential)))


async def test_concurrent_link_revocations_withdraw_once(client):
    user = (await client.post("/api/users", json={"nickname": "alice"})).json()
    path = f"/api/users/{user['id']}/links"
    link = (await client.get(path)).json()[0]
    responses = await asyncio.gather(
        *(client.post(f"{path}/{link['id']}/revoke") for _ in range(2))
    )
    assert all(response.status_code == 200 for response in responses)
    assert sorted(response.json()["withdrew"] for response in responses) == [False, True]
    assert sorted(response.json()["complete"] for response in responses) == [False, True]


async def test_stale_session_counts_the_links_that_are_active_now(client, session):
    from control.app.services import links

    user = (await client.post("/api/users", json={"nickname": "alice"})).json()
    path = f"/api/users/{user['id']}/links"
    second = (await client.post(path, json={"label": "second"})).json()
    held = await links.list_links(session, user["id"])
    assert len(held) == 2
    assert (await client.post(f"{path}/{second['id']}/revoke")).status_code == 200
    updated = await links.set_limit(session, user["id"], 1)
    assert updated.effective_link_limit == 1
    await links.set_limit(session, user["id"], 2)
    replacement, _ = await links.create_link(session, user["id"], label="replacement")
    assert replacement.is_active


@pytest.mark.parametrize("surface", ["api", "panel"])
async def test_partial_link_revocation_is_a_persistent_warning(
    client, session, reality_params, accepting_nodes, surface
):
    from control.app.models import Node

    from .test_adding_a_user_reaches_the_nodes import a_serving_node

    node_id = await a_serving_node(
        client, reality_params, name="entry", address="192.0.2.71"
    )
    user = (await client.post("/api/users", json={"nickname": "alice"})).json()
    assert user["complete"] is True
    assert user["nodes_updated"] == [node_id]
    node = await session.get(Node, node_id)
    node.ssh_private_key = None
    await session.commit()
    path = f"/panel/users/{user['id']}"
    link = (await client.get(f"/api/users/{user['id']}/links")).json()[0]
    for _ in range(2):
        response = await client.post(f"{path}/links/{link['id']}/revoke")
        assert response.status_code == 200
        assert "innerHTML:#banner-slot" in response.text
        assert "banner-failure" in response.text
        assert "innerHTML:#toast-slot" not in response.text
    assert (await client.get(link["url"])).status_code == 404

    # Revoking the person later cannot confirm the earlier failed link withdrawal:
    # its credential rows are gone, so this call has no record of that node to push.
    revoked_user = await client.post(f"/{surface}/users/{user['id']}/revoke")
    assert revoked_user.status_code == 200
    if surface == "api":
        assert revoked_user.json()["withdrew"] is True
        assert revoked_user.json()["complete"] is False
        assert "earlier link withdrawals" in revoked_user.json()["summary"]
    else:
        assert "innerHTML:#banner-slot" in revoked_user.text
        assert "innerHTML:#toast-slot" not in revoked_user.text
        assert "earlier link withdrawals" in revoked_user.text


async def test_refused_panel_values_are_preserved(client):
    user = (await client.post("/api/users", json={"nickname": "alice"})).json()
    path = f"/panel/users/{user['id']}"
    refused = await _submit_limit(client, f"{path}/link-limit", data={"link_limit": "0"})
    assert refused.status_code == 422
    assert 'value="0"' in refused.text
    assert 'id="link-limit-error"' in refused.text


async def test_ll_4_ll_5_ll_6_live_default_and_equal_override(client, session):
    """LL-4, LL-5, LL-6: an equal override survives a default edit until cleared."""
    from control.app.models.user import LinkDefault

    user = (await client.post("/api/users", json={"nickname": "alice"})).json()
    path = f"/api/users/{user['id']}"
    assert (await client.patch(path, json={"link_limit": 15})).status_code == 200
    await session.execute(update(LinkDefault).values(link_limit=1))
    await session.commit()
    assert (await client.post(f"{path}/links", json={"label": "second"})).status_code == 201
    cleared = await client.patch(path, json={"link_limit": None})
    assert cleared.json()["effective_link_limit"] == 1
    assert (await client.post(f"{path}/links", json={"label": "third"})).status_code == 409
    assert len((await client.get(f"{path}/links")).json()) == 2


async def test_ll_7_missing_default_refuses_initial_and_later_links(client, session):
    """LL-7: both creation paths require a stored default for an inheriting user."""
    from control.app.models.user import LinkDefault

    existing = (await client.post("/api/users", json={"nickname": "alice"})).json()
    await session.execute(delete(LinkDefault))
    await session.commit()
    assert (await client.post("/api/users", json={"nickname": "bob"})).status_code == 409
    path = f"/api/users/{existing['id']}/links"
    assert (await client.post(path, json={"label": "second"})).status_code == 409
    assert len((await client.get(path)).json()) == 1


def test_panel_limit_integer_syntax_ll_3():
    """LL-3: reject empty and malformed numeric input."""
    from control.app.errors import DomainError
    from control.app.panel.routes import _parse_link_limit

    for value in ("", "2.5", "1_5", "1e2", "1" * 100):
        with pytest.raises(DomainError):
            _parse_link_limit(value)
    assert _parse_link_limit("2147483647") == 2147483647


async def test_panel_default_requires_session_ll_2(anonymous):
    """LL-2: a default edit requires an operator session."""
    result = await anonymous.post("/panel/settings/link-limit", data={"link_limit": "4"})
    assert result.status_code == 303
    assert result.headers["location"] == "/panel/login"


def test_settings_change_opens_a_short_limit_form():
    """LL-4: the Preferences row opens a single editable field."""
    from control.app.panel.routes import TEMPLATES

    page = TEMPLATES.get_template("panel/screens/settings.html").render(
        default_limit=17, csrf_token="session-token",
    )
    target = re.search(r'data-open="([^"]+)">change', page)[1]
    dialog = page.split(f'<dialog class="choices" id="{target}"')[1].split("</dialog>")[0]
    assert "HASHI_DEFAULT_USER_LINK_LIMIT" not in page
    assert "Links per user" in dialog and 'value="17"' in dialog
    assert 'name="csrf_token" value="session-token"' in dialog
    assert 'data-dismiss>cancel' in dialog and 'type="submit">save' in dialog


async def test_saved_default_survives_a_new_connection_ll_10(client, app):
    """LL-4, LL-8, LL-10: lowering the default preserves links and blocks new ones."""
    from control.app.models.user import LinkDefault

    user = (await client.post("/api/users", json={"nickname": "alice"})).json()
    path = f"/api/users/{user['id']}/links"
    assert (await client.post(path, json={"label": "tablet"})).status_code == 201
    issued = (await client.get(path)).json()
    default = "/panel/settings/link-limit"
    saved = await _submit_limit(client, default, data={"link_limit": "1"})
    assert saved.status_code == 200 and "Default link limit set to 1" in saved.text
    await app.state.database.dispose()
    async with app.state.database.engine.connect() as connection:
        assert await connection.scalar(select(LinkDefault.link_limit)) == 1
    assert 'value="1"' in (await client.get("/panel/settings")).text
    assert (await client.post(path, json={"label": "blocked"})).status_code == 409
    panel = f"/panel/users/{user['id']}/links"
    assert (await client.post(panel, data={"label": "blocked"})).status_code == 422
    for link in issued:
        assert (await client.get(link["url"])).status_code == 200
    await _submit_limit(client, default, data={"link_limit": "3"})
    added = await client.post(panel, data={"label": "phone"})
    assert added.status_code == 200 and "3 / 3" in added.text


async def test_panel_limits_ll_3_ll_4_ll_5_ll_6_ll_8(client):
    """LL-3, LL-4, LL-5, LL-6, LL-8: edits preserve links and distinguish equal overrides."""
    user = (await client.post("/api/users", json={"nickname": "example"})).json()
    path = f"/panel/users/{user['id']}"
    default = "/panel/settings/link-limit"
    saved = await _submit_limit(client, default, data={"link_limit": "2"}, htmx=False)
    assert saved.status_code == 303 and saved.headers["location"] == "/panel/settings"
    await client.post(f"{path}/links", data={"label": "tablet"})
    equal = await _submit_limit(client, f"{path}/link-limit", htmx=True, data={"link_limit": "2"})
    assert "2 / 2" in equal.text and "(override)" in equal.text
    for url in (default, f"{path}/link-limit"):
        for rejected in ({}, {"csrf_token": "invalid"}):
            result = await client.post(url, data={**rejected, "link_limit": "9"})
            assert result.status_code == 403
    assert 'value="2"' in (await client.get("/panel/settings")).text
    retained = await client.get(f"{path}/links")
    assert "2 / 2" in retained.text and "(override)" in retained.text
    assert "over limit" not in equal.text
    await _submit_limit(client, default, data={"link_limit": "1"})
    invalid = await _submit_limit(client, default, data={"link_limit": "2147483648"})
    assert invalid.status_code == 422
    assert 'role="alert"' in invalid.text and 'value="1"' in invalid.text
    retained = await client.get(f"{path}/links")
    assert "2 / 2" in retained.text and "use the default" in retained.text
    cleared = await _submit_limit(client, f"{path}/link-limit", data={})
    assert "2 / 1" in cleared.text and "(default)" in cleared.text
    assert "over limit" in cleared.text
    table = await client.get("/panel/users/table")
    assert "2 / 1" in table.text and "over limit" in table.text


async def test_scoped_link_missing_default_ll_7(client, session):
    """LL-7: a missing default blocks opening and submitting only for inheriting users."""
    from control.app.models.user import LinkDefault

    user = (await client.post("/api/users", json={"nickname": "example"})).json()
    path = f"/api/users/{user['id']}"
    new = f"/panel/users/{user['id']}/links/new"
    form = await client.get(new)
    token = re.search(r'name="csrf_token" value="([^"]+)"', form.text)[1]
    data = {"csrf_token": token, "scope": "public"}
    first, = (await client.get(f"{path}/links")).json()

    await session.execute(delete(LinkDefault))
    await session.commit()
    for response in (await client.get(new), await client.post(new, data=data)):
        assert response.status_code == 422
        assert 'role="alert"' in response.text
        assert "default link limit is unavailable" in response.text
    remaining, = (await client.get(f"{path}/links")).json()
    assert remaining["id"] == first["id"] and remaining["revoked_at"] is None

    assert (await client.patch(path, json={"link_limit": 2})).status_code == 200
    assert (await client.get(new)).status_code == 200
    assert (await client.post(new, data=data)).status_code == 200
    assert len((await client.get(f"{path}/links")).json()) == 2
    assert "Link limit reached" in (await client.get(new)).text


async def test_scoped_link_rechecks_the_limit_after_opening_the_form(client):
    """PM-6, LL-5, LL-6, LL-7: a saved override controls scoped issuance until cleared."""
    user = (await client.post("/api/users", json={"nickname": "example"})).json()
    path = f"/panel/users/{user['id']}"
    default = "/panel/settings/link-limit"
    await _submit_limit(client, default, data={"link_limit": "2"})
    await _submit_limit(client, f"{path}/link-limit", data={"link_limit": "2"})
    new = f"{path}/links/new"
    form = await client.get(new)
    token = re.search(r'name="csrf_token" value="([^"]+)"', form.text)[1]
    data = {"csrf_token": token, "scope": "public"}
    await _submit_limit(client, default, data={"link_limit": "1"})
    assert (await client.post(new, data=data)).status_code == 200
    await _submit_limit(client, default, data={"link_limit": "3"})
    blocked = await client.post(new, data=data)
    assert blocked.status_code == 422 and "Link limit reached" in blocked.text
    assert "Limit · 2" in blocked.text
    await _submit_limit(client, f"{path}/link-limit", data={})
    assert (await client.post(new, data=data)).status_code == 200
    assert "3 / 3" in (await client.get(f"{path}/links")).text


@pytest.mark.parametrize("count,over", [(1, False), (2, False), (3, True)])
def test_dialog_marks_only_excess_links_ll_8(count, over):
    """LL-8: equality is at capacity and only a larger count is over limit."""
    from control.app.panel.routes import TEMPLATES

    dialog = TEMPLATES.get_template("panel/user_links_dialog.html").render(
        active_count=count,
        user={"nickname": "example", "link_limit": 2, "effective_link_limit": 2},
        issued=[],
    )
    assert f"{count} / 2" in dialog
    assert "(override)" in dialog
    assert ("over limit" in dialog) is over


def test_limit_form_token_belongs_to_one_session_ll_2():
    """LL-2: a second session's valid form token cannot authorize a limit edit."""
    from fastapi import HTTPException, Request

    from control.app.panel.routes import _limit_form_token, _verify_limit_form

    first = Request({"type": "http", "session": {}})
    second = Request({"type": "http", "session": {}})
    first_token = _limit_form_token(first)
    second_token = _limit_form_token(second)
    _verify_limit_form(first, first_token)
    for invalid in ("", "é", second_token):
        with pytest.raises(HTTPException) as refused:
            _verify_limit_form(first, invalid)
        assert refused.value.status_code == 403
