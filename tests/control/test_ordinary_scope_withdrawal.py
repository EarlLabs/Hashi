"""Ordinary withdrawals and private recipients.

WHAT: Check the recorded host set and the confirmation seen by the operator.
WHY: A dead URL does not establish that the last host stopped accepting its key.
HOW: PostgreSQL sessions behind the API and panel, with only simulated host I/O.
"""

import re
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from control.app.models import Credential, PendingWithdrawal, Subscription
from control.app.panel.routes import TEMPLATES
from control.app.services import access, apply, nodes
from edge.bootstrap import NodeUnreachable
from edge.health import listening

from .test_a_private_node_reaches_only_its_user import _node, _user
from .test_a_retired_node_is_never_applied_back_into_service import retire


@pytest.mark.parametrize("target", ["link", "user"])
@pytest.mark.parametrize("failure", ["offline", "unmeasured", "retired", "removed"])
async def test_ordinary_revoke_keeps_each_host_until_confirmed(
    client, session, reality_params, accepting_nodes, monkeypatch, target, failure
):
    """PN-3, PN-4: A normal revoke has no earlier ownership change to save its host."""
    user_id = await _user(client, "anna")
    path = f"/api/users/{user_id}"
    assert (await client.post(f"{path}/links", json={"label": "tablet"})).status_code == 201
    first, second = (await client.get(f"{path}/links")).json()
    host = await _node(client, reality_params, name="north")
    assert (await client.post(f"/api/nodes/{host}/apply")).status_code == 200
    revoke = f"{path}/revoke" if target == "user" else f"{path}/links/{first['id']}/revoke"
    both = {first["id"], second["id"]}
    lost_listener = failure in {"retired", "removed"}
    withdrawn = both if target == "user" or lost_listener else {first["id"]}
    pending = select(PendingWithdrawal.subscription_id, PendingWithdrawal.node_id)
    assert not (await session.execute(pending)).all()

    with monkeypatch.context() as fault:
        if failure == "offline":
            def unreachable(target):
                raise NodeUnreachable("fixture offline")

            fault.setattr(apply, "NodeConnection", unreachable)
        elif failure == "unmeasured":
            async def no_ports(connection):
                return None

            async def no_answers(connection, *, checks, about):
                return {name: None for name in checks}

            fault.setattr(listening, "bound_ports", no_ports)
            fault.setattr(apply.serving.serving_question, "ask", no_answers)
        elif failure == "retired":
            await retire(client, host)
        else:
            listener = await session.scalar(select(Credential.node_transport_id).where(
                Credential.subscription_id == first["id"]
            ))
            # A prior attempt may already be awaiting confirmation for one link.
            session.add(PendingWithdrawal(subscription_id=second["id"], node_id=host))
            await session.flush()
            assert await nodes.remove_transport(session, node_transport_id=listener) == host
        if lost_listener:
            assert set(await session.execute(pending)) == {(key, host) for key in both}
        result = (await client.post(revoke)).json()

    assert result["withdrew"] and not result["complete"]
    assert host in result["nodes_failed"] and not result["nodes_updated"]
    if failure == "unmeasured":
        assert "serving could not be verified" in result["summary"]
    assert set(await session.execute(pending)) == {(key, host) for key in withdrawn}
    assert not await session.scalar(select(Credential.id).where(
        Credential.subscription_id.in_(withdrawn)
    ))
    assert (await client.get(first["url"])).status_code == 404
    table = (await client.get("/panel/users/table")).text
    assert "Withdrawn access is not confirmed" in table and "north" in table
    retried = (await client.post(revoke)).json()
    assert not retried["withdrew"] and not retried["complete"]
    if target == "link":
        assert await session.scalar(select(Subscription.id).where(
            Subscription.id == second["id"], Subscription.revoked_at.is_(None)
        )) == second["id"]
    if lost_listener:
        assert host in retried["nodes_failed"] and not retried["nodes_updated"]
        assert set(await session.execute(pending)) == {(key, host) for key in withdrawn}
        if failure == "removed":
            await nodes.enable_and_grant(session, node_id=host, transport_name="vless-reality",
                                         params=reality_params)
            assert set(await session.execute(pending)) == {(key, host) for key in both}
            assert (await client.post(f"/api/nodes/{host}/apply")).status_code == 200
            assert not (await session.execute(pending)).all()
    else:
        assert retried["nodes_updated"] == [host]
        assert not (await session.execute(pending)).all()
        if target == "link":
            assert (await client.get(second["url"])).status_code == 200


async def test_private_grant_survives_revoked_primary_in_panel(
    client, session, reality_params, accepting_nodes
):
    """PN-1: A configured grant needs neither activity nor an active primary owner."""
    owner = await _user(client, "anna")
    guest = await _user(client, "boris")
    host = await _node(client, reality_params, name="north")
    path = f"/panel/nodes/{host}"
    assert (await client.post(f"{path}/owner", data={"owner": owner})).status_code == 200
    await access.update_user_scope(session, guest, access.UserScope(private_ids=[host]))
    assert (await client.post(f"/api/nodes/{host}/apply")).status_code == 200
    assert "only anna receives" not in (await client.get("/panel/nodes")).text
    assert (await client.post(f"/api/users/{owner}/revoke")).json()["complete"]
    for url in ("/panel/nodes", f"{path}/owner", f"{path}/edit"):
        body = (await client.get(url)).text
        assert "Additional configured users · boris" in body
        assert "nobody receives this node" not in body
    assert host in await access.effective_node_ids(session, guest)
    await access.update_user_scope(session, guest, access.UserScope())
    assert "Additional configured users" not in (await client.get(f"{path}/owner")).text


def test_preexisting_duplicate_labels_are_distinguishable_in_each_dialog():
    user = SimpleNamespace(nickname="Alex", id="a", is_active=True,
                           link_limit=None, effective_link_limit=15)
    issued = [SimpleNamespace(id=key, label="tablet", is_active=True, inherit_scope=True)
              for key in ("aaaaaaaa-1", "bbbbbbbb-2")]
    for link in issued:
        name = f"tablet · {link.id[:8]}"
        for dialog in ("user_links", "link_result", "link_scope", "revoke_link"):
            html = TEMPLATES.get_template(f"panel/{dialog}_dialog.html").render(
                user=user, issued=issued, active_count=2, values={}, selected=link, link=link,
                inherit=True, handed={"links": [{"url": "/sub/fixture"}]}, included=[],
            )
            assert name in html
            if dialog == "user_links":
                assert html.count(name) >= 2


async def test_panel_names_reserve_revoked_and_arbitrary_labels(client):
    user = await _user(client, "anna")
    path = f"/panel/users/{user}/links"
    inventory = f"/api/users/{user}/links"
    assert (await client.post(path, data={"label": "Link 3"})).status_code == 200
    first, named = (await client.get(inventory)).json()
    assert (await client.post(f"{path}/{first['id']}/revoke")).status_code == 200
    form = (await client.get(f"{path}/new")).text
    token = re.search(r'name="csrf_token" value="([^"]+)"', form)[1]
    result = await client.post(f"{path}/new", data={"scope": "public", "csrf_token": token})
    assert result.status_code == 200
    _, _, created = (await client.get(inventory)).json()
    assert created["label"] == "Link 4"
    assert (await client.post(f"{path}/{named['id']}/revoke")).status_code == 200
    refusal = await client.post(path, data={"label": " link 3 "})
    assert refusal.status_code == 422 and 'aria-invalid="true"' in refusal.text
    for url in (path, f"/panel/users/{user}/subscription?link_id={created['id']}",
                f"{path}/{created['id']}/access", f"{path}/{created['id']}/revoke"):
        body = (await client.get(url)).text
        assert f"Link 4 · {created['id'][:8]}" in body


async def test_old_link_without_saved_hosts_cannot_confirm_whole_user_revoke(client, session):
    """LL-8: A revoked subscription alone gives no evidence of host replacement."""
    user = await _user(client, "anna")
    path = f"/api/users/{user}"
    first, = (await client.get(f"{path}/links")).json()
    assert (await client.post(f"{path}/links/{first['id']}/revoke")).status_code == 200
    assert not await session.scalar(select(PendingWithdrawal.node_id))
    result = (await client.post(f"{path}/revoke")).json()
    assert result["withdrew"] and not result["complete"]
    assert "earlier link withdrawals" in result["summary"]
