"""User and link node selection on PostgreSQL.

WHAT: Exercise the effective policy, including primary transfers and bound listeners.
WHY: A public entry and a stale link pick must never confer private access.
HOW: Use the session fixture and local topology records with no host operations.
"""

import datetime

import pytest
from sqlalchemy import delete, select

from control.app.errors import DomainError
from control.app.models import (
    Credential,
    Node,
    NodeState,
    NodeTransport,
    SubscriptionNode,
    TransportPurpose,
    User,
    UserNodeGrant,
)
from control.app.services import access, nodes, subscriptions, users


async def _person(session, name):
    person = User(nickname=name)
    session.add(person)
    await session.flush()
    link = subscriptions.issue(session, person)
    await session.flush()
    return person.id, link.id


async def _node(session, name, *, owner=None, state=NodeState.ACTIVE):
    node = Node(name=name, address=f"{name}.test", location_label=name,
                owner_user_id=owner, state=state)
    session.add(node)
    await session.flush()
    return node.id


async def test_public_defaults_extra_private_access_and_link_intersection(session):
    owner, primary = await _person(session, "owner")
    user, inherited = await _person(session, "guest")
    selected = subscriptions.issue(session, await users.get_user(session, user), label="picked")
    public = await _node(session, "public")
    private = await _node(session, "private", owner=owner)
    draft = await _node(session, "draft", state=NodeState.DRAFT)
    assert await access.effective_node_ids(session, owner, primary) == {public, private}
    assert await access.effective_node_ids(session, user, inherited) == {public}
    assert await access.effective_node_ids(session, user, primary) == set()

    await access.set_user_scope(session, user, all_public=True, private_ids=[private])
    await access.set_link_scope(session, user, selected.id, node_ids=[private])
    later = await _node(session, "later")
    assert await access.effective_node_ids(session, user, inherited) == {public, later, private}
    assert await access.effective_node_ids(session, user, selected.id) == {private}
    assert await session.scalar(select(Node.owner_user_id).where(Node.id == private)) == owner

    await access.set_user_scope(session, user, all_public=False, public_ids=[later, draft])
    assert await access.effective_node_ids(session, user, inherited) == {later}
    assert await access.effective_node_ids(session, user, selected.id) == set()
    assert await access.effective_node_ids(session, user, require_serving=False) == {later, draft}
    for choice in ([], [public], [draft], [later, private], ["unknown"]):
        with pytest.raises(DomainError):
            await access.set_link_scope(session, user, selected.id, node_ids=choice)
    with pytest.raises(DomainError):
        await access.set_link_scope(session, user, primary, node_ids=None)
    with pytest.raises(DomainError):
        await access.set_user_scope(session, user, all_public=False, public_ids=[private])
    with pytest.raises(DomainError):
        await access.set_user_scope(session, user, all_public=False)
    assert await access.effective_node_ids(session, user, selected.id) == set()
    await access.set_link_scope(session, user, selected.id, node_ids=None)
    assert await access.effective_node_ids(session, user, selected.id) == {later}
    selected.revoked_at = datetime.datetime.now(datetime.UTC)
    await session.flush()
    assert await access.effective_node_ids(session, user, selected.id) == set()
    (await users.get_user(session, user)).revoked_at = selected.revoked_at
    await session.flush()
    assert await access.effective_node_ids(session, user, inherited) == set()


async def test_pn_3_public_picks_cannot_turn_into_private_grants(session):
    """PN-3: privatizing drops public picks, even when the link becomes empty."""
    first, first_link = await _person(session, "first")
    second, second_link = await _person(session, "second")
    target = await _node(session, "target")
    other = await _node(session, "other")
    await access.set_user_scope(session, second, all_public=False, public_ids=[other, target])
    await access.set_link_scope(session, second, second_link, node_ids=[target])
    await nodes.set_owner(session, node_id=target, owner_user_id=first)
    assert await access.effective_node_ids(session, first, first_link) == {other, target}
    assert await access.effective_node_ids(session, second) == {other}
    assert await session.get(SubscriptionNode, (second_link, target)) is None
    await nodes.set_owner(session, node_id=target, owner_user_id=None)
    assert await access.effective_node_ids(session, second) == {other}
    assert await access.effective_node_ids(session, second, second_link) == set()
    await access.set_link_scope(session, first, first_link, node_ids=[target])
    await session.execute(delete(Node).where(Node.id == target))
    assert await access.effective_node_ids(session, first, first_link) == set()


async def _transport(session, node_id, name, **fields):
    # The existing AmneziaWG pair has no TCP machine identity. Its listeners use Reality.
    relay = fields.get("purpose") in TransportPurpose.relays()
    row = NodeTransport(node_id=node_id, config_name=name,
                        transport_name="amneziawg" if relay else "vless-reality",
                        **fields)
    session.add(row)
    await session.flush()
    return row


async def test_pn_3_pn_5_pn_10_bound_entry_and_direct_access_follow_ownership(session):
    """PN-3, PN-5, PN-10: both paths require current access, with separate extra grants."""
    first, original = await _person(session, "first")
    second, promoted = await _person(session, "second")
    guest, extra = await _person(session, "guest")
    entry = await _node(session, "entry")
    leaf = await _node(session, "leaf", owner=first)
    ordinary = await _transport(session, entry, "ordinary")
    direct = await _transport(session, leaf, "direct")
    near = await _transport(session, entry, "near", dedicated=True,
                            purpose=TransportPurpose.RELAY_ENTRY)
    far = await _transport(session, leaf, "far", dedicated=True,
                           purpose=TransportPurpose.RELAY_LEAF, peer_node_transport_id=near.id)
    near.peer_node_transport_id = far.id
    listener = await _transport(session, entry, "bound", dedicated=True, bound_hop_id=near.id)
    both = {ordinary.id, direct.id, listener.id}
    assert await access.effective_transport_ids(session, first, original) == both
    assert await access.effective_transport_ids(session, guest, extra) == {ordinary.id}
    for person in (guest, second):
        await access.set_user_scope(session, person, all_public=True, private_ids=[leaf])
    assert await access.effective_transport_ids(session, guest, extra) == both
    await access.set_link_scope(session, guest, extra, node_ids=[entry])
    assert await access.effective_transport_ids(session, guest, extra) == {ordinary.id}
    await access.set_link_scope(session, guest, extra, node_ids=[leaf])
    assert await access.effective_transport_ids(session, guest, extra) == {direct.id}
    await access.set_link_scope(session, guest, extra, node_ids=None)

    async def holders():
        return set(await session.scalars(select(Credential.user_id).where(
            Credential.node_transport_id.in_([direct.id, listener.id])
        )))

    await users.grant_everywhere(session, await users.get_user(session, first))
    assert await holders() == {first}
    await nodes.set_owner(session, node_id=leaf, owner_user_id=second)
    assert await holders() == {second, guest}
    assert await access.effective_transport_ids(session, first, original) == {ordinary.id}
    assert await access.effective_transport_ids(session, second, promoted) == both
    assert await session.get(UserNodeGrant, (second, leaf)) is None
    assert await access.effective_transport_ids(session, guest, extra) == both
    await nodes.set_owner(session, node_id=leaf, owner_user_id=first)
    assert await access.effective_transport_ids(session, second, promoted) == {ordinary.id}
    assert await holders() == {first, guest}
    await nodes.set_owner(session, node_id=leaf, owner_user_id=None)
    assert await access.effective_transport_ids(session, second, promoted) == both
    await nodes.set_owner(session, node_id=leaf, owner_user_id=first)
    assert await access.effective_transport_ids(session, guest, extra) == {ordinary.id}
    assert await holders() == {first}
    far.peer_node_transport_id = None
    await session.flush()
    remaining = await access.effective_transport_ids(session, first, original)
    assert remaining == {ordinary.id, direct.id}

    # Reciprocal pointers alone cannot authorize a TCP hop without machine identities.
    far.peer_node_transport_id = near.id
    near.transport_name = far.transport_name = "vless-reality"
    await session.flush()
    assert await access.effective_transport_ids(session, first, original) == remaining


async def test_scoped_pool_capacity_withdrawal_and_link_inheritance(
    client, session, nothing_retired, monkeypatch,
):
    """A full pool affects only links that use it, including on an edited selection."""
    from control.app.errors import Conflict
    from control.app.services import apply, delivery, links

    from .test_every_user_holds_their_own_address import a_node, enable_pool

    async def unconfirmed(session, node_ids):
        return dict.fromkeys(node_ids)

    monkeypatch.setattr(apply, "apply_nodes", unconfirmed)
    pool = await a_node(client, name="pool", address="192.0.2.61")
    other = await a_node(client, name="other", address="192.0.2.62")
    await nodes.set_node_state(session, node_id=other, state=NodeState.ACTIVE)
    first = await users.create_user(session, nickname="first")
    first_id = first.id
    inherited = (await links.list_links(session, first_id))[0].id
    second = await users.create_user(
        session, nickname="second", scope=access.UserScope(False, public_ids=[other])
    )
    second_id = second.id
    response = await enable_pool(client, pool, "wireguard", pool_size=1)
    assert response.status_code == 201
    await nodes.set_node_state(session, node_id=pool, state=NodeState.ACTIVE)
    picked, _ = await links.create_link(session, first_id, label="picked", node_ids=[other])
    picked_id = picked.id
    assert not await subscriptions.config_files_for(session, first, subscription_id=picked_id)
    assert len(await subscriptions.config_files_for(session, first, subscription_id=inherited)) == 1
    with pytest.raises(Conflict):
        await access.update_link_scope(session, first_id, picked_id, node_ids=None)
    assert await access.effective_node_ids(session, first_id, picked_id) == {other}
    with pytest.raises(Conflict):
        await access.update_user_scope(session, second_id, access.UserScope())
    assert await access.effective_node_ids(session, second_id) == {other}
    with pytest.raises(DomainError):
        await links.create_link(session, second_id, label="forged", node_ids=[pool])
    assert len(await links.list_links(session, second_id)) == 1

    # A stale credential in a withdrawn selection must never yield a client key.
    await access.set_link_scope(session, first_id, inherited, node_ids=[other])
    node = await nodes.get_node(session, pool)
    assert not await delivery.artifacts_for_node(session, node, node.transports)
    assert not await subscriptions.config_files_for(
        session, await users.get_user(session, first_id), subscription_id=inherited
    )
    await session.rollback()
    removed = await access.update_link_scope(session, first_id, inherited, node_ids=[other])
    assert removed[pool].why == apply.NotUpdated.UNCONFIRMED
    await access.update_link_scope(session, first_id, picked_id, node_ids=None)
    assert await access.effective_node_ids(session, first_id, picked_id) == {pool, other}
    assert list(await session.scalars(select(Credential.subscription_id))) == [picked_id]


async def test_link_admission_racing_a_scope_change_cannot_restore_removed_credentials(
    session, app, monkeypatch,
):
    """Either lock order leaves every link with only the surviving listener."""
    import asyncio

    from sqlalchemy.ext.asyncio import AsyncSession

    from control.app.services import apply, links

    async def unconfirmed(session, node_ids):
        return dict.fromkeys(node_ids)

    monkeypatch.setattr(apply, "apply_nodes", unconfirmed)
    keep = await _node(session, "keep")
    remove = await _node(session, "remove")
    kept = await _transport(session, keep, "keep")
    await _transport(session, remove, "remove")
    user = await users.create_user(session, nickname="racing")
    user_id = user.id
    async with AsyncSession(
        app.state.database.engine, expire_on_commit=False, autoflush=False
    ) as issuing, asyncio.timeout(10):
        await asyncio.gather(
            links.create_link(issuing, user_id, label="racing"),
            access.update_user_scope(session, user_id, access.UserScope(False, public_ids=[keep])),
        )
    held = (await session.execute(select(
        Credential.subscription_id, Credential.node_transport_id
    ).where(Credential.user_id == user_id))).all()
    assert len({link for link, _ in held}) == 2
    assert {listener for _, listener in held} == {kept.id}
