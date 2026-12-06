"""Manual Telegram admission and immutable account binding.

WHAT: admit by username, bind on first private message, and resolve owner targets.
WHY: a recycled username must not take over a bound identity or revive revoked links.
HOW: one transaction lock serializes admission/binding; credentials commit together
     with admission before node I/O. Revoked admissions can be explicitly replaced.
"""

import re

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from control.app.errors import Conflict, DomainError, NotFound
from control.app.models import Subscription, TelegramAccount, User
from control.app.models.base import new_id
from control.app.services import onboarding, users

# Short collectible usernames are legitimate too. Telegram's sender record is
# the authority on ownership; this check bounds and normalizes admission input.
_USERNAME = re.compile(r"[a-zA-Z0-9_]{1,32}\Z")
# Database-scoped transaction lock, used only while changing Telegram identities.
_IDENTITIES_LOCK = 42420013


def username(value: str) -> str:
    value = value.removeprefix("@")
    if not _USERNAME.fullmatch(value):
        raise DomainError("use a Telegram @username: 1–32 letters, digits or underscores")
    return value.lower()


async def _lock(session: AsyncSession) -> None:
    await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _IDENTITIES_LOCK})


async def _create(
    session: AsyncSession, *, handle: str | None, telegram_id: int | None = None
) -> tuple[User, onboarding.ReachOutcome]:
    label = f"@{handle}" if handle else "Telegram owner"
    if await session.scalar(select(User.id).where(User.nickname == label)):
        label = f"{label} {new_id()[:16]}"
    created = await users.create_users(session, nicknames=[label], commit=False)
    user = created.users[0]
    session.add(TelegramAccount(user_id=user.id, username=handle, telegram_id=telegram_id))
    await session.commit()
    reached = await onboarding.reach(session, created.node_ids)
    await session.refresh(user)
    return user, reached


async def admit(session: AsyncSession, handle: str) -> tuple[User, onboarding.ReachOutcome]:
    handle = username(handle)
    await _lock(session)
    previous = await session.scalar(
        select(TelegramAccount).where(TelegramAccount.username == handle)
        .execution_options(populate_existing=True)
    )
    if previous is not None:
        user = await users.get_user(session, previous.user_id)
        await session.refresh(user, ["revoked_at"])
        if user.is_active:
            raise Conflict("this Telegram username is already approved; use /users")
        # Re-admission is an explicit new grant. No revoked User or link is revived.
        await session.delete(previous)
        await session.flush()
    return await _create(session, handle=handle)


async def connect(session: AsyncSession, user_id: str, handle: str) -> User:
    """Explicitly grant Telegram access to an existing active User, keeping its links.

    Identity changes serialize with admission and first binding. Lock the User too
    so revocation cannot race the active check. Existing accounts are never moved
    or replaced; repeating the same grant preserves any bound numeric identity.
    """
    handle = username(handle)
    await _lock(session)
    found = await session.scalar(select(User.id).where(User.id == user_id).with_for_update())
    if found is None:
        raise NotFound("no such user; copy the User ID from /users")
    user = await users.get_user(session, user_id)
    await session.refresh(user, ["revoked_at"])
    if not user.is_active:
        raise Conflict("this user is revoked; connecting Telegram cannot restore access")
    current = await session.scalar(
        select(TelegramAccount).where(TelegramAccount.user_id == user_id)
        .execution_options(populate_existing=True)
    )
    if current is not None:
        if current.username != handle:
            raise Conflict("this user already has a Telegram account; use /users")
        await session.commit()
        return user
    previous = await session.scalar(
        select(TelegramAccount.user_id).where(TelegramAccount.username == handle)
    )
    if previous is not None:
        raise Conflict("this Telegram username is already connected to another user; use /users")
    session.add(TelegramAccount(user_id=user.id, username=handle))
    await session.commit()
    return user


async def resolve(
    session: AsyncSession, *, telegram_id: int, handle: str | None, owner: bool = False
) -> tuple[User | None, onboarding.ReachOutcome | None]:
    await _lock(session)
    bound = await session.scalar(
        select(TelegramAccount).where(TelegramAccount.telegram_id == telegram_id)
        .execution_options(populate_existing=True)
    )
    if bound is not None:
        user = await users.get_user(session, bound.user_id)
        await session.refresh(user, ["revoked_at", "link_limit"])
        if user.is_active:
            await session.commit()
            return user, None

    # A revoked binding denies access by itself. Only a separate, live admission
    # matching the current sender username (or configured owner authority) can
    # replace it. The old User and all its links remain revoked.
    account = None
    if handle is not None:
        try:
            normalized = username(handle)
        except DomainError:
            normalized = None
        if normalized:
            account = await session.scalar(
                select(TelegramAccount).where(
                    TelegramAccount.username == normalized,
                    TelegramAccount.telegram_id.is_(None),
                ).execution_options(populate_existing=True)
            )
    if account is not None:
        # Serialize first binding with withdrawal of this pending admission.
        await session.scalar(
            select(User.id).where(User.id == account.user_id).with_for_update()
        )
        user = await users.get_user(session, account.user_id)
        await session.refresh(user, ["revoked_at", "link_limit"])
        if user.is_active:
            if bound is not None:
                await session.delete(bound)
                await session.flush()
            account.telegram_id = telegram_id
            await session.commit()
            return user, None
    if owner:
        if bound is not None:
            await session.delete(bound)
            await session.flush()
        return await _create(session, handle=None, telegram_id=telegram_id)
    await session.commit()
    return None, None


async def inventory(session: AsyncSession) -> list[tuple[User, TelegramAccount | None, int]]:
    """Every user, with optional Telegram admission and its active link count."""
    active_links = (
        select(func.count(Subscription.id))
        .where(
            Subscription.user_id == User.id,
            Subscription.revoked_at.is_(None),
            User.revoked_at.is_(None),
        )
        .correlate(User)
        .scalar_subquery()
    )
    return list((await session.execute(
        select(User, TelegramAccount, active_links).select_from(User)
        .outerjoin(TelegramAccount, TelegramAccount.user_id == User.id)
        .order_by(User.created_at, User.id)
        .execution_options(populate_existing=True)
    )).unique().all())


async def target(session: AsyncSession, value: str, *, owner_id: int) -> User:
    """Resolve an admission username or any User ID, preserving owner access."""
    if value.startswith("@"):
        account = await session.scalar(
            select(TelegramAccount).where(TelegramAccount.username == username(value))
        )
        if account is None:
            raise NotFound("no such Telegram user; use /users")
        user = await users.get_user(session, account.user_id)
    else:
        user = await users.get_user(session, value)
        account = await session.scalar(
            select(TelegramAccount).where(TelegramAccount.user_id == user.id)
        )
    if account is not None and account.telegram_id == owner_id:
        raise Conflict("use /removelink to remove your own links; the owner keeps bot access")
    return user
