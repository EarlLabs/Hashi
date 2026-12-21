"""Access changes across a host write.

WHAT: Preserve withdrawal evidence, current grants and caller-owned ORM rows.
WHY: A draft's first configuration can reach the host before the node is active.
HOW: Pause the existing accepting host or the activation transaction while
     a second PostgreSQL session changes the fleet. No external connections.
"""

import asyncio

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from control.app.errors import NothingToApply
from control.app.models import Credential, Node, NodeState, NodeTransport, PendingWithdrawal
from control.app.services import (
    access,
    apply,
    links,
    nodes,
    subscriptions,
    telegram_accounts,
    users,
)
from edge.bootstrap import NodeUnreachable

from .test_a_private_node_reaches_only_its_user import _node, _user


@pytest.mark.parametrize("scope", ["user", "link"])
async def test_narrowing_during_first_push_keeps_host_until_replacement(
    client, session, reality_params, accepting_nodes, monkeypatch, scope,
):
    user = await _user(client, "recipient")
    link = (await links.list_links(session, user))[0].id
    other = await nodes.create_node(
        session, name="other", address="192.0.2.72", location_label="Other"
    )
    await nodes.set_node_state(session, node_id=other.id, state=NodeState.ACTIVE)
    host = await _node(client, reality_params, name="draft")
    pending = select(PendingWithdrawal.node_id).where(PendingWithdrawal.subscription_id == link)
    placed = asyncio.Event()
    release = asyncio.Event()
    place = apply.node_stack.place_config

    async def hold_after_write(connection, **kwargs):
        await place(connection, **kwargs)
        placed.set()
        await release.wait()

    with monkeypatch.context() as patch:
        patch.setattr(apply.node_stack, "place_config", hold_after_write)
        push = asyncio.create_task(client.post(f"/api/nodes/{host}/apply"))
        try:
            async with asyncio.timeout(10):
                await placed.wait()
                assert await session.scalar(pending) == host
                if scope == "link":
                    result = await access.update_link_scope(
                        session, user, link, node_ids=[other.id]
                    )
                else:
                    result = await access.update_user_scope(
                        session, user, access.UserScope(False, public_ids=[other.id])
                    )
                assert result[host].why == apply.NotUpdated.OUT_OF_SERVICE
                release.set()
                assert (await push).status_code == 502
        finally:
            release.set()
            if not push.done():
                push.cancel()
            await asyncio.gather(push, return_exceptions=True)

    assert await session.scalar(pending) == host
    held = select(Credential.id).where(Credential.subscription_id == link)
    assert await session.scalar(held) is None
    assert await session.scalar(select(Node.state).where(Node.id == host)) == NodeState.DRAFT

    def offline(target):
        raise NodeUnreachable("fixture offline")

    with monkeypatch.context() as patch:
        patch.setattr(apply, "NodeConnection", offline)
        assert (await client.post(f"/api/nodes/{host}/apply")).status_code == 502
    assert await session.scalar(pending) == host
    assert (await client.post(f"/api/nodes/{host}/apply")).status_code == 200
    assert await session.scalar(pending) is None


async def test_confirmed_omission_survives_parking_during_apply(
    client, session, reality_params, accepting_nodes, monkeypatch,
):
    recipient = await _user(client, "recipient")
    owner = await _user(client, "owner")
    link = (await links.list_links(session, recipient))[0].id
    host = await _node(client, reality_params, name="shared")
    assert (await client.post(f"/api/nodes/{host}/apply")).status_code == 200
    await nodes.set_owner(session, node_id=host, owner_user_id=owner)
    pending = select(PendingWithdrawal.node_id).where(PendingWithdrawal.subscription_id == link)
    assert await session.scalar(pending) == host
    restart = apply.node_stack.restart

    async def park(connection):
        await restart(connection)
        await nodes.set_node_state(session, node_id=host, state=NodeState.DRAFT)

    monkeypatch.setattr(apply.node_stack, "restart", park)
    async with asyncio.timeout(10):
        assert (await client.post(f"/api/nodes/{host}/apply")).status_code == 502
    assert await session.scalar(pending) is None
    assert await session.scalar(select(Node.state).where(Node.id == host)) == NodeState.DRAFT


async def test_refused_apply_releases_locks_and_preserves_loaded_user(
    client, session, accepting_nodes,
):
    person = await users.get_user(session, await _user(client, "held"))
    empty = await nodes.create_node(
        session, name="empty", address="192.0.2.78", location_label="Empty"
    )
    with pytest.raises(NothingToApply):
        await apply.apply_node(session, node_id=empty.id)
    assert not session.in_transaction()
    assert person.nickname == "held"
    assert not await subscriptions.config_files_for(session, person)


async def test_first_apply_uses_listener_activated_after_discovery(
    client, session, accepting_nodes, reality_params, monkeypatch,
):
    user = await _user(client, "recipient")
    host = await _node(client, reality_params, name="draft")
    discover = apply.enabled_transports
    added = None

    async def activate_between_reads(handle, node):
        nonlocal added
        rows = await discover(handle, node)
        if added is None:
            added = await nodes.enable_and_grant(
                session, node_id=host, transport_name="vless-reality",
                params={**reality_params, "port": 9443},
            )
        return rows

    monkeypatch.setattr(apply, "enabled_transports", activate_between_reads)
    async with asyncio.timeout(10):
        result = await client.post(f"/api/nodes/{host}/apply")
    assert result.status_code == 200
    assert added.config_name in result.json()["transports_applied"]
    assert await session.scalar(select(Credential.id).where(
        Credential.user_id == user, Credential.node_transport_id == added.id
    ))


async def test_empty_cleanup_rechecks_placement_after_waiting_for_host_writer(
    client, session, accepting_nodes, reality_params, monkeypatch,
):
    node = await nodes.create_node(
        session, name="empty", address="192.0.2.78", location_label="Empty"
    )
    await apply._lock_host_writer(session, node.id)
    waiting = asyncio.Event()
    acquire = apply._lock_host_writer

    async def wait_for_host(handle, node_id):
        waiting.set()
        await acquire(handle, node_id)

    async def unexpected_cleanup(*args):
        pytest.fail("A newer placement must not lose delivery files")

    monkeypatch.setattr(apply, "_lock_host_writer", wait_for_host)
    monkeypatch.setattr(apply, "_take_delivery_back", unexpected_cleanup)
    push = asyncio.create_task(client.post(f"/api/nodes/{node.id}/apply"))
    try:
        async with asyncio.timeout(10):
            await waiting.wait()
            await nodes.enable_and_grant(session, node_id=node.id, transport_name="vless-reality",
                                         params=reality_params)
            assert (await push).status_code == 502
    finally:
        await session.rollback()
        if not push.done():
            push.cancel()
        await asyncio.gather(push, return_exceptions=True)


@pytest.mark.parametrize("source", ["api", "bot"])
@pytest.mark.parametrize("reenable", [False, True])
async def test_listener_activation_and_admission_are_serialized(
    app, client, session, accepting_nodes, reality_params, monkeypatch, source, reenable,
):
    host = await _node(client, reality_params, name="serving")
    listener = await session.scalar(select(NodeTransport.id).where(NodeTransport.node_id == host))
    if reenable:
        await nodes.set_transport_enabled(session, node_transport_id=listener, enabled=False)
    await nodes.set_node_state(session, node_id=host, state=NodeState.ACTIVE)

    async def admit():
        if source == "api":
            return await _user(client, "new")
        async with AsyncSession(
            app.state.database.engine, expire_on_commit=False, autoflush=False
        ) as bot:
            person, _ = await telegram_accounts.admit(bot, "new")
            return person.id

    # Pause after activation read its population, before its transaction
    # commits. An admission must wait, then see the newly enabled listener.
    population = users.list_users
    admission = None

    async def paused(handle):
        nonlocal admission
        rows = await population(handle)
        if handle is session:
            admission = asyncio.create_task(admit())
            while not await handle.scalar(text(
                "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE NOT granted "
                "AND relation = 'users'::regclass "
                "AND pg_backend_pid() = ANY(pg_blocking_pids(pid)))"
            )):
                assert not admission.done()
                await asyncio.sleep(0)
        return rows

    monkeypatch.setattr(users, "list_users", paused)
    try:
        async with asyncio.timeout(10):
            if reenable:
                await nodes.set_transport_enabled(session, node_transport_id=listener, enabled=True)
            else:
                extra = await nodes.enable_and_grant(
                    session, node_id=host, transport_name="vless-reality",
                    params={**reality_params, "port": 9443},
                )
                listener = extra.id
            person = await admission
    finally:
        if admission and not admission.done():
            admission.cancel()
            await asyncio.gather(admission, return_exceptions=True)
    assert await session.scalar(select(Credential.id).where(
        Credential.user_id == person, Credential.node_transport_id == listener
    ))
