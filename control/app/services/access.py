"""User and subscription node access.

WHAT: Resolve active users' public selections, primary ownership and extra private
      grants, intersected with an optional active link belonging to that user.
WHY: A named link can lose its last node without becoming an inheriting link.
     A dedicated listener requires both its entry and the validated far node.
HOW: Validate encrypted hop identities, then check current bindings and grants
     together. Grant preparation can include nodes still being configured.
     Use update_user_scope and update_link_scope for edits. The lower-level
     set_* operations only flush selections for composition during admission.
"""

from collections.abc import Collection
from dataclasses import dataclass

from sqlalchemy import delete, null, select, true, tuple_, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from control.app.errors import DomainError
from control.app.models import (
    Credential,
    Node,
    NodeState,
    NodeTransport,
    PendingWithdrawal,
    Subscription,
    SubscriptionNode,
    TransportPurpose,
    User,
    UserNodeGrant,
)


@dataclass(frozen=True)
class UserScope:
    """The operator's selection, keeping public picks separate from private grants."""

    all_public: bool = True
    public_ids: Collection[str] = ()
    private_ids: Collection[str] = ()


def node_scope(*, links: bool, require_serving: bool):
    """Project eligible (user, link, node) triples. Omit links for user choices."""
    from control.app.services.apply import cannot_serve_again  # noqa: PLC0415

    states = NodeState.serving() if require_serving else [
        state for state in NodeState if not cannot_serve_again(state)
    ]
    grant = UserNodeGrant
    public = Node.owner_user_id.is_(None)
    query = (
        select(User.id.label("user_id"), Node.id.label("node_id"))
        .join_from(Node, User, true())
        .outerjoin(grant, (grant.node_id == Node.id) & (grant.user_id == User.id))
        .where(
            User.revoked_at.is_(None), Node.state.in_(states),
            (public & (User.all_public | grant.private.is_(False)))
            | (Node.owner_user_id == User.id)
            | (~public & grant.private.is_(True)),
        )
    )
    if not links:
        return query.add_columns(null().label("subscription_id"))
    pick = SubscriptionNode
    return (
        query.add_columns(Subscription.id.label("subscription_id"))
        .join(Subscription, Subscription.user_id == User.id)
        .outerjoin(pick, (pick.node_id == Node.id) & (pick.subscription_id == Subscription.id))
        .where(
            Subscription.revoked_at.is_(None),
            Subscription.inherit_scope | pick.node_id.is_not(None),
        )
    )


async def transport_scope(
    session: AsyncSession, *, links: bool = True, require_serving: bool = True,
    include_disabled: bool = False,
):
    """Project (user, link, listener) triples, checking both ends for the SAME link.

    Disabled rows are candidates only for capacity and credential retention.
    Broken bindings never become direct routes.
    """
    from control.app.services import relay  # noqa: PLC0415

    allowed = node_scope(links=links, require_serving=require_serving).cte()
    far = allowed.alias()
    exits = (await relay.eligible_exits(
        session, require_serving=require_serving, include_disabled=include_disabled
    )).subquery()
    row = NodeTransport
    direct = row.dedicated.is_(False) & row.bound_hop_id.is_(None)
    return (
        select(allowed.c.user_id, allowed.c.subscription_id, row.id.label("transport_id"))
        .join_from(row, allowed, allowed.c.node_id == row.node_id)
        .outerjoin(exits, exits.c.listener_id == row.id)
        .outerjoin(far, (far.c.node_id == exits.c.exit_id)
                   & (far.c.user_id == allowed.c.user_id)
                   & (far.c.subscription_id == allowed.c.subscription_id if links else true()))
        .where(
            row.purpose == TransportPurpose.USERS,
            true() if include_disabled else row.enabled.is_(True),
            direct | far.c.node_id.is_not(None),
        ).correlate(None)
    )


async def credential_allowed(
    session: AsyncSession, *, require_serving: bool = True, include_disabled: bool = False,
):
    """Filter credentials in the same statement that reads their material."""
    return tuple_(
        Credential.user_id, Credential.subscription_id, Credential.node_transport_id
    ).in_(await transport_scope(
        session, require_serving=require_serving, include_disabled=include_disabled
    ))


async def effective_node_ids(
    session: AsyncSession, user_id: str, subscription_id: str | None = None,
    *, require_serving: bool = True,
) -> set[str]:
    """Omit the subscription for the user's own scope, including link form choices."""
    scope = node_scope(
        links=subscription_id is not None, require_serving=require_serving
    ).subquery()
    query = select(scope.c.node_id).where(scope.c.user_id == user_id)
    if subscription_id is not None:
        query = query.where(scope.c.subscription_id == subscription_id)
    return set(await session.scalars(query))


async def effective_transport_ids(
    session: AsyncSession, user_id: str, subscription_id: str | None = None,
    *, require_serving: bool = True,
) -> set[str]:
    """Only enabled user listeners in the current effective scope."""
    scope = (await transport_scope(
        session, links=subscription_id is not None, require_serving=require_serving
    )).subquery()
    query = select(scope.c.transport_id).where(scope.c.user_id == user_id)
    if subscription_id is not None:
        query = query.where(scope.c.subscription_id == subscription_id)
    return set(await session.scalars(query))


async def revoke_credentials(session: AsyncSession, credentials: Collection[Credential]) -> None:
    """Under the user's lock, retain every link/host pair until measured replacement."""
    pairs = {(row.subscription_id, row.node_transport.node_id) for row in credentials}
    if pairs:
        await session.execute(insert(PendingWithdrawal).values([
            {"subscription_id": link_id, "node_id": node_id}
            for link_id, node_id in sorted(pairs)
        ]).on_conflict_do_nothing())
    for credential in credentials:
        await session.delete(credential)


async def withdraw_ineligible(session: AsyncSession, *conditions) -> None:
    """Under the topology lock, record every old host before deleting lost identities."""
    allowed = await credential_allowed(session, require_serving=False, include_disabled=True)
    lost = (
        select(Credential.id, Credential.subscription_id, NodeTransport.node_id)
        .join_from(Credential, NodeTransport, Credential.node_transport_id == NodeTransport.id)
        .where(*conditions, ~allowed)
    ).subquery()
    await session.execute(insert(PendingWithdrawal).from_select(
        ["subscription_id", "node_id"], select(lost.c.subscription_id, lost.c.node_id).distinct()
    ).on_conflict_do_nothing())
    await session.execute(delete(Credential).where(
        Credential.id.in_(select(lost.c.id))
    ).execution_options(synchronize_session="fetch"))


async def _lock_active_user(session: AsyncSession, user_id: str) -> None:
    found = await session.scalar(select(User.id).where(
        User.id == user_id, User.revoked_at.is_(None)
    ).with_for_update())
    if found is None:
        raise DomainError("Select an active user.")


async def set_user_scope(
    session: AsyncSession, user_id: str, *, all_public: bool,
    public_ids: Collection[str] = (), private_ids: Collection[str] = (),
) -> None:
    """Replace selections. Keep the form's visibility classes to reject stale choices.

    Primary ownership is independent of the additional grants edited here.
    """
    await _lock_active_user(session, user_id)
    public, private = set(public_ids), set(private_ids)
    if not all_public and not public and not private:
        # Primary access is read-only in the grants editor. Check it under
        # the same lock so an old form cannot grant a transferred node.
        owned = await session.scalar(select(Node.id).where(
            Node.owner_user_id == user_id, Node.state != NodeState.RETIRED
        ).limit(1))
        if not owned:
            raise DomainError("Select a node or include all public nodes.")
    if all_public and public:
        raise DomainError("Choose all public nodes or individual public nodes.")
    selected = public | private
    owners = dict((await session.execute(
        select(Node.id, Node.owner_user_id).where(
            Node.id.in_(selected), Node.state != NodeState.RETIRED
        )
    )).all())
    if (owners.keys() != selected or any(owners[n] is not None for n in public)
            or any(owners[n] is None for n in private)):
        raise DomainError("Node access changed. Reopen the form and select nodes again.")

    await session.execute(update(User).where(User.id == user_id).values(all_public=all_public))
    await session.execute(delete(UserNodeGrant).where(UserNodeGrant.user_id == user_id))
    session.add_all(
        UserNodeGrant(user_id=user_id, node_id=n, private=n in private)
        for n in selected if owners[n] != user_id
    )
    await session.flush()


async def set_link_scope(
    session: AsyncSession, user_id: str, subscription_id: str,
    *, node_ids: Collection[str] | None,
) -> None:
    """None inherits. A new named selection must be nonempty and wholly eligible."""
    await _lock_active_user(session, user_id)
    link = await session.scalar(select(Subscription.id).where(
        Subscription.id == subscription_id, Subscription.user_id == user_id,
        Subscription.revoked_at.is_(None),
    ))
    if link is None:
        raise DomainError("Select an active link belonging to this user.")
    selected = set(node_ids or ())
    if node_ids is not None:
        if not selected:
            raise DomainError("Select at least one node.")
        if not selected <= await effective_node_ids(session, user_id):
            raise DomainError("Choose only nodes available to this user.")

    await session.execute(update(Subscription).where(Subscription.id == link)
                          .values(inherit_scope=node_ids is None))
    await session.execute(delete(SubscriptionNode).where(SubscriptionNode.subscription_id == link))
    session.add_all(SubscriptionNode(subscription_id=link, node_id=n) for n in selected)
    await session.flush()


async def change_owner(session: AsyncSession, node: Node, owner_id: str | None) -> set[str]:
    """Move primary access under the topology lock. Return remaining additional users.

    Privatizing a public node invalidates other people's old public picks, even
    on a later return to public service. A private transfer keeps independent
    grants, but promoting a grantee absorbs their grant into ownership.
    """
    previous = node.owner_user_id
    grant = UserNodeGrant
    pick = SubscriptionNode
    if owner_id is None:
        # Keep individual selections on publication. All-public users already
        # follow this node, so they need no redundant individual selection.
        await session.execute(delete(grant).where(
            grant.node_id == node.id, grant.user_id.in_(select(User.id).where(User.all_public))
        ).execution_options(synchronize_session="fetch"))
        await session.execute(update(grant).where(grant.node_id == node.id).values(private=False))
    else:
        remove = delete(grant).where(grant.node_id == node.id)
        links = select(Subscription.id)
        if previous is None:
            links = links.where(Subscription.user_id != owner_id)
        else:
            remove = remove.where(grant.user_id.in_([previous, owner_id]))
            links = links.where(Subscription.user_id == previous)
        await session.execute(remove)
        await session.execute(delete(pick).where(
            pick.node_id == node.id, pick.subscription_id.in_(links)
        ).execution_options(synchronize_session="fetch"))

    node.owner_user_id = owner_id
    await session.flush()
    return set(await session.scalars(select(grant.user_id).where(
        grant.node_id == node.id, grant.private.is_(True),
    )))


async def update_user_scope(session: AsyncSession, user_id: str, scope: UserScope):
    """Commit this user's access and credentials together, then apply changed hosts.

    Returns node id -> None on success or apply.NodeNotUpdated. A failed push
    leaves the new scope committed and any unconfirmed withdrawals outstanding.
    """
    return await _update(session, user_id, scope=scope)


async def update_link_scope(
    session: AsyncSession, user_id: str, subscription_id: str, *, node_ids: Collection[str] | None,
):
    """Commit and apply a link selection. None restores inheritance."""
    return await _update(session, user_id, subscription_id=subscription_id, node_ids=node_ids)


async def _update(
    session: AsyncSession, user_id: str, *, scope: UserScope | None = None,
    subscription_id: str | None = None, node_ids: Collection[str] | None = None,
):
    from control.app.services import addresses, nodes, revocation, users  # noqa: PLC0415

    try:
        # Take this before any row lock. An older host render must finish before
        # withdrawal, and concurrent admissions must see the committed policy.
        await nodes.lock_topology(session)
        if scope is not None:
            await set_user_scope(
                session, user_id, all_public=scope.all_public,
                public_ids=scope.public_ids, private_ids=scope.private_ids,
            )
        else:
            await set_link_scope(session, user_id, subscription_id, node_ids=node_ids)

        conditions = [Credential.user_id == user_id]
        links = select(Subscription).where(
            Subscription.user_id == user_id, Subscription.revoked_at.is_(None)
        )
        if subscription_id is not None:
            conditions.append(Credential.subscription_id == subscription_id)
            links = links.where(Subscription.id == subscription_id)
        await withdraw_ineligible(session, *conditions)
        serving = await nodes.serving_transports(session)
        granted = set()
        active = await session.scalars(links.execution_options(populate_existing=True))
        for link in active.unique():
            await addresses.check_link(session, serving, user_id, link.id)
            fresh = await users.grant_link_on(session, link.user, link, serving)
            granted.update(credential.node_transport_id for credential in fresh)
        hosts = list(dict.fromkeys(row.node_id for row in serving if row.id in granted))
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    return await revocation.apply_changes(session, user_id, hosts, link_id=subscription_id)
