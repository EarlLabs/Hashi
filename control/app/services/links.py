"""Independent subscription links owned by a user.

WHAT: list, create, revoke and limit the links a person can hold.
WHY: each device needs credentials of its own, while the person remains one user.
HOW: lock the user row through each mutation, commit credentials before pushing,
     and reuse the fleet's existing apply and revocation outcomes.
"""

import datetime
from collections.abc import Collection

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from control.app.errors import Conflict, DomainError, NotFound
from control.app.models import AuditAction, Credential, Subscription, User
from control.app.models.user import LinkDefault
from control.app.services import access, addresses, audit, nodes, onboarding, subscriptions, users
from control.app.settings import MAX_USER_LINK_LIMIT


async def list_links(session: AsyncSession, user_id: str) -> list[Subscription]:
    await users.get_user(session, user_id)
    return list(
        (
            await session.scalars(
                select(Subscription)
                .where(Subscription.user_id == user_id)
                .order_by(Subscription.created_at, Subscription.id)
                .execution_options(populate_existing=True)
            )
        ).unique()
    )


async def get_link(session: AsyncSession, user_id: str, link_id: str) -> Subscription:
    link = await session.scalar(
        select(Subscription)
        .where(Subscription.id == link_id, Subscription.user_id == user_id)
        .execution_options(populate_existing=True)
    )
    if link is None:
        raise NotFound("no such link for this user")
    return link


async def _lock_user(session: AsyncSession, user_id: str) -> User:
    # Columns only avoids locking the nullable sides of joined ORM relationships.
    found = await session.scalar(select(User.id).where(User.id == user_id).with_for_update())
    if found is None:
        raise NotFound("no such user")
    user = await users.get_user(session, user_id)
    await session.refresh(user, ["revoked_at", "link_limit"])
    return user


async def set_limit(session: AsyncSession, user_id: str, limit: int | None) -> User:
    if limit is not None and (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or not 1 <= limit <= MAX_USER_LINK_LIMIT
    ):
        raise DomainError(f"the link limit must be a whole number from 1 to {MAX_USER_LINK_LIMIT}")
    user = await _lock_user(session, user_id)
    if not user.is_active:
        raise Conflict("cannot change the link limit of a revoked user")
    if user.link_limit != limit:
        user.link_limit = limit
        audit.record(session, AuditAction.USER_LINK_LIMIT_SET, first_label=user.nickname)
    await session.commit()
    await session.refresh(user, ["stored_limit"])
    return user


class LinkLimitReached(Conflict):
    def __init__(self, limit: int, active: int) -> None:
        self.active = active
        self.limit = limit
        super().__init__(f"this user has reached their limit of {limit} active links")


async def default_limit(session: AsyncSession, *, lock: bool = False) -> int:
    query = select(LinkDefault.link_limit).where(LinkDefault.id == 1)
    if lock:
        query = query.with_for_update(read=True)
    value = await session.scalar(query)
    if value is None:
        raise Conflict("the default link limit is unavailable")
    return value


async def set_default_limit(session: AsyncSession, limit: int) -> None:
    if not 1 <= limit <= MAX_USER_LINK_LIMIT:
        raise DomainError(f"the link limit must be a whole number from 1 to {MAX_USER_LINK_LIMIT}")
    row = await session.get(LinkDefault, 1, with_for_update=True)
    if row is None:
        raise Conflict("the default link limit is unavailable")
    row.link_limit = limit
    await session.commit()


async def check_capacity(session: AsyncSession, user: User) -> None:
    """Caller owns the user row (newly inserted or locked until commit)."""
    effective = user.link_limit
    if effective is None:
        effective = await default_limit(session, lock=True)
    active = await session.scalar(
        select(func.count()).select_from(Subscription).where(
            Subscription.user_id == user.id, Subscription.revoked_at.is_(None)
        )
    )
    if active >= effective:
        raise LinkLimitReached(effective, active)


async def create_link(
    session: AsyncSession, user_id: str, *, label: str | None,
    node_ids: Collection[str] | None = None, unique_label: bool = False,
) -> tuple[Subscription, onboarding.ReachOutcome]:
    if label is not None:
        label = label.strip()
        if not label or len(label) > 64:
            raise DomainError("a link label must contain between 1 and 64 characters")
    user = await _lock_user(session, user_id)
    if not user.is_active:
        raise Conflict("cannot add a link to a revoked user")
    await check_capacity(session, user)
    # Choose panel names under the same lock as issuance. Revoked names stay
    # reserved and other clients may already have supplied a numbered label.
    if label is None or unique_label:
        history = list(await session.scalars(
            select(Subscription.label).where(Subscription.user_id == user_id)
        ))
        used = {name.strip().casefold() for name in history}
        if label is None:
            number = len(history) + 1
            while f"link {number}" in used:
                number += 1
            label = f"Link {number}"
        elif label.casefold() in used:
            raise Conflict("Choose a label this user has not used before.")
    serving = await nodes.serving_transports(session)
    link = subscriptions.issue(session, user, label=label)
    await session.flush()
    try:
        if node_ids is not None:
            await access.set_link_scope(session, user_id, link.id, node_ids=node_ids)
        await addresses.check_link(session, serving, user_id, link.id)
        granted = await users.grant_link_on(session, user, link, serving)
    except DomainError:
        await session.rollback()
        raise
    granted_on = {credential.node_transport_id for credential in granted}
    affected = list(dict.fromkeys(row.node_id for row in serving if row.id in granted_on))
    audit.record(session, AuditAction.LINK_ADDED, first_label=user.nickname)
    await session.commit()
    reached = await onboarding.reach(session, affected)
    await session.refresh(link)
    return link, reached


async def revoke_link(session: AsyncSession, user_id: str, link_id: str):
    from control.app.services import revocation

    user = await _lock_user(session, user_id)
    link = await get_link(session, user_id, link_id)
    withdrew = link.revoked_at is None and user.is_active
    credentials = list(
        (
            await session.scalars(select(Credential).where(Credential.subscription_id == link.id))
        ).unique()
    )
    affected = list({row.node_transport.id: row.node_transport for row in credentials}.values())
    await access.revoke_credentials(session, credentials)
    link.revoked_at = link.revoked_at or datetime.datetime.now(datetime.UTC)
    if withdrew:
        audit.record(session, AuditAction.LINK_REVOKED, first_label=user.nickname)
    await session.commit()
    return await revocation.push_withdrawal(
        session, affected, revocation.RevocationOutcome(user_id=user_id, withdrew=withdrew),
        link_id=link_id,
    )
