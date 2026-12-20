"""Approved private Telegram accounts manage only their own links.

WHAT: admission, binding, ownership and revocation through the bot's real dispatcher.
WHY: usernames are mutable; an approval must not become authority over another user.
HOW: real PostgreSQL and HTTP delivery, with the Telegram transport recorded in memory.
"""

import asyncio
import re

import httpx
import pytest
from sqlalchemy import select, update

from control.app.errors import Conflict
from control.app.models import Credential, Node, TelegramAccount, User
from control.app.services import links, revocation, telegram_accounts, telegram_bot, users
from control.app.services.telegram_api import TelegramApi

from .test_the_bot_answers_the_owner_and_nobody_else import (
    API_URL,
    OWNER,
    TOKEN,
    FakeTelegram,
    an_update,
)


@pytest.fixture
def telegram():
    return FakeTelegram()


@pytest.fixture
async def api(telegram):
    async with TelegramApi(
        token=TOKEN, api_url=API_URL, transport=httpx.MockTransport(telegram)
    ) as client:
        yield client


ALICE = 777001
BOB = 777002


async def say(session, api, settings, telegram, text, sender=OWNER, username=None):
    update = an_update(text, sender=sender, chat=sender)
    if username is not None:
        update["message"]["from"]["username"] = username
    before = len(telegram.texts)
    await telegram_bot.handle_update(
        session, api, update, owner_id=OWNER, base_url=settings.public_base_url
    )
    return "\n".join(telegram.texts[before:])


def link_ids(text):
    return re.findall(r"/removelink ([0-9a-f-]{36})", text)


def urls(text):
    return re.findall(r"https?://\S+/sub/[^\s?]+", text)


async def test_admitted_user_claims_username_and_manages_links(
    session, api, settings, telegram, client
):
    await say(session, api, settings, telegram, "/adduser @Alice_test")
    first = await say(session, api, settings, telegram, "/links", ALICE, "ALICE_test")
    assert "1 / 15" in first
    assert len(link_ids(first)) == 1
    first_url = urls(first)[0]
    added = await say(session, api, settings, telegram, "/addlink laptop", ALICE, "alice_test")
    assert "laptop" in added
    assert (await client.get(first_url)).status_code == 200
    all_links = await say(session, api, settings, telegram, "/links", ALICE, "renamed_alice")
    assert "2 / 15" in all_links
    assert len(link_ids(all_links)) == 2
    assert await say(session, api, settings, telegram, "/links", BOB, "alice_test") == ""
    await say(session, api, settings, telegram, f"/removelink {link_ids(first)[0]}", ALICE)
    assert (await client.get(first_url)).status_code == 404
    assert (await client.get(urls(added)[0])).status_code == 200


async def test_owner_has_personal_links_and_users_cannot_administer(
    session, api, settings, telegram
):
    own = await say(session, api, settings, telegram, "/links")
    assert "1 / 15" in own
    await say(session, api, settings, telegram, "/adduser @alice_test")
    await say(session, api, settings, telegram, "/start", ALICE, "alice_test")
    forbidden = await say(
        session, api, settings, telegram, f"/removelink {link_ids(own)[0]}", ALICE
    )
    assert "no such link" in forbidden.lower()
    for command in (
        "/users", "/adduser @evil_user", "/removeuser @alice_test", "/nodes", "/apply x",
        "/connectuser somebody @evil_user",
    ):
        reply = await say(session, api, settings, telegram, command, ALICE)
        assert "owner" in reply.lower()
        assert "/sub/" not in reply
    assert "1 / 15" in await say(session, api, settings, telegram, "/links")


async def test_removing_user_cuts_off_bot_and_every_link_and_readmission_is_fresh(
    session, api, settings, telegram, client
):
    await say(session, api, settings, telegram, "/adduser @alice_test")
    first = await say(session, api, settings, telegram, "/links", ALICE, "alice_test")
    added = await say(session, api, settings, telegram, "/addlink laptop", ALICE)
    removed = await say(session, api, settings, telegram, "/removeuser @alice_test")
    assert "revoked" in removed.lower() or "withdrawn" in removed.lower()
    assert await say(session, api, settings, telegram, "/links", ALICE, "alice_test") == ""
    for url in urls(first) + urls(added):
        assert (await client.get(url)).status_code == 404
    await say(session, api, settings, telegram, "/adduser @alice_test")
    fresh = await say(session, api, settings, telegram, "/links", ALICE, "alice_test")
    assert "1 / 15" in fresh
    assert not set(urls(fresh)) & set(urls(first) + urls(added))


@pytest.mark.parametrize("sender", [OWNER, ALICE])
async def test_ll_9_personal_commands_report_live_capacity(
    session, api, settings, telegram, sender
):
    """LL-9: both personal routes report live capacity, including over-limit refusals."""
    if sender == ALICE:
        await say(session, api, settings, telegram, "/adduser @alice_test")
    listing = await say(session, api, settings, telegram, "/links", sender, "alice_test")
    assert "1 / 15" in listing
    await links.set_default_limit(session, 3)
    added = await say(session, api, settings, telegram, "/addlink laptop", sender)
    assert "2 / 3" in added
    user_id = await session.scalar(select(User.id))
    await links.set_limit(session, user_id, 1)
    refused = await say(session, api, settings, telegram, "/addlink extra", sender)
    assert "limit of 1" in refused and "2 / 1" in refused
    remove_command = f"/removelink {link_ids(added)[0]}"
    removed = await say(session, api, settings, telegram, remove_command, sender)
    assert "Link revoked." in removed and "1 / 1" in removed


async def test_ll_8_capacity_refusals_leave_room_to_revoke(session, api, settings, telegram):
    """LL-8: repeated refusals leave the user able to free a slot immediately."""
    from control.app.models.user import LinkDefault

    await session.execute(update(LinkDefault).values(link_limit=2))
    await session.commit()
    await say(session, api, settings, telegram, "/adduser @alice_test")
    await say(session, api, settings, telegram, "/start", ALICE, "alice_test")
    await say(session, api, settings, telegram, "/addlink laptop", ALICE)
    for _ in range(telegram_bot.LINK_CHANGES_PER_MINUTE):
        refused = await say(session, api, settings, telegram, "/addlink extra", ALICE)
        assert "limit of 2" in refused
    listing = await say(session, api, settings, telegram, "/links", ALICE)
    assert "2 / 2" in listing
    await say(session, api, settings, telegram, f"/removelink {link_ids(listing)[0]}", ALICE)
    assert "1 / 2" in await say(session, api, settings, telegram, "/links", ALICE)


@pytest.mark.parametrize("extra", [
    {"forward_origin": {}}, {"forward_date": 1}, {"business_connection_id": "x"},
    {"via_bot": {}}, {"sender_chat": {}},
])
async def test_indirect_messages_cannot_claim_admission(session, api, settings, telegram, extra):
    await say(session, api, settings, telegram, "/adduser @alice_test")
    update = an_update("/links", sender=ALICE, chat=ALICE, **extra)
    update["message"]["from"]["username"] = "alice_test"
    before = len(telegram.texts)
    await telegram_bot.handle_update(
        session, api, update, owner_id=OWNER, base_url=settings.public_base_url
    )
    assert len(telegram.texts) == before
    account = await session.scalar(select(TelegramAccount))
    assert account.telegram_id is None


@pytest.mark.parametrize("handle", ["@-a", "@with space", "@alice_test\n@bob_test", "@" + "x" * 33])
async def test_invalid_admission_creates_nobody(session, api, settings, telegram, handle):
    reply = await say(session, api, settings, telegram, "/adduser " + handle)
    assert "username" in reply
    assert not list(await session.scalars(select(User)))


@pytest.mark.parametrize("handle", ["tiny", "n" * 32])
async def test_short_and_maximum_length_usernames_can_join(
    session, api, settings, telegram, handle
):
    await say(session, api, settings, telegram, "/adduser @" + handle)
    assert "1 / 15" in await say(session, api, settings, telegram, "/links", ALICE, handle)


async def test_removed_account_can_claim_a_new_admission_after_renaming(
    session, api, settings, telegram, client
):
    await say(session, api, settings, telegram, "/adduser @alice_test")
    old = await say(session, api, settings, telegram, "/links", ALICE, "alice_test")
    await say(session, api, settings, telegram, "/removeuser @alice_test")
    assert await say(session, api, settings, telegram, "/links", ALICE, "renamed_alice") == ""
    await say(session, api, settings, telegram, "/adduser @renamed_alice")
    fresh = await say(session, api, settings, telegram, "/links", ALICE, "renamed_alice")
    assert "1 / 15" in fresh
    assert (await client.get(urls(old)[0])).status_code == 404
    assert not set(urls(old)) & set(urls(fresh))
    assert await say(session, api, settings, telegram, "/links", BOB, "alice_test") == ""


async def test_owner_can_get_fresh_personal_access_after_panel_revocation(
    session, api, settings, telegram, client
):
    old = await say(session, api, settings, telegram, "/links")
    account = await session.scalar(select(TelegramAccount))
    assert (await client.post(f"/api/users/{account.user_id}/revoke")).status_code == 200
    fresh = await say(session, api, settings, telegram, "/links")
    assert "1 / 15" in fresh
    assert (await client.get(urls(old)[0])).status_code == 404
    assert not set(urls(old)) & set(urls(fresh))


async def test_existing_nickname_is_never_claimed_without_explicit_admission(
    session, api, settings, telegram
):
    legacy = await users.create_user(session, nickname="@alice_test")
    assert await say(session, api, settings, telegram, "/links", ALICE, "alice_test") == ""
    await say(session, api, settings, telegram, "/adduser @alice_test")
    account = await session.scalar(select(TelegramAccount))
    assert account.user_id != legacy.id


async def test_owner_claims_an_admission_and_cannot_revoke_own_bot_access(
    session, api, settings, telegram
):
    await say(session, api, settings, telegram, "/adduser @owner_test")
    assert "1 / 15" in await say(session, api, settings, telegram, "/links", OWNER, "owner_test")
    assert len(list(await session.scalars(select(User)))) == 1
    assert "owner keeps" in await say(
        session, api, settings, telegram, "/removeuser @owner_test"
    )
    account = await session.scalar(select(TelegramAccount))
    assert "owner keeps" in await say(
        session, api, settings, telegram, f"/removeuser {account.user_id}"
    )
    assert "1 / 15" in await say(session, api, settings, telegram, "/links")


async def test_user_inventory_includes_panel_users_real_names_counts_and_telegram_states(
    session, api, settings, telegram
):
    await say(session, api, settings, telegram, "/links")
    owner_account = await session.scalar(select(TelegramAccount))
    owner = await session.get(User, owner_account.user_id)
    owner.nickname = "river"
    await session.commit()
    for label in ("laptop", "tablet", "desktop"):
        await links.create_link(session, owner.id, label=label)

    household = await users.create_user(session, nickname="household")
    await links.set_limit(session, household.id, 7)
    await links.create_link(session, household.id, label="second")
    retired_link, _ = await links.create_link(session, household.id, label="retired")
    await links.revoke_link(session, household.id, retired_link.id)
    await say(session, api, settings, telegram, "/adduser @alice_test")
    await say(session, api, settings, telegram, "/adduser @bob_test")
    await say(session, api, settings, telegram, "/links", BOB, "bob_test")
    retired = await users.create_user(session, nickname="retired-person")
    await revocation.revoke_user(session, user_id=retired.id)

    listed = await say(session, api, settings, telegram, "/users")
    assert "Users (5):" in listed
    assert "river — active\nLinks: 4 / 15\nTelegram: owner — ready" in listed
    assert "household — active\nLinks: 2 / 7\nTelegram: not connected" in listed
    assert "@alice_test — awaiting first message" in listed
    assert "@bob_test — ready" in listed
    assert "retired-person — revoked\nLinks: 0 / 15" in listed
    assert f"/removeuser {household.id}" in listed
    assert f"/removeuser {owner.id}" not in listed
    assert f"/removeuser {retired.id}" not in listed
    assert not urls(listed)
    assert len(list(await session.scalars(select(TelegramAccount)))) == 3


async def test_owner_can_remove_a_panel_user_by_id_without_granting_telegram_access(
    session, api, settings, telegram, client
):
    legacy = await users.create_user(session, nickname="panel-person")
    second, _ = await links.create_link(session, legacy.id, label="second")
    first = next(
        link for link in await links.list_links(session, legacy.id) if link.id != second.id
    )
    legacy_urls = [f"/sub/{first.token}", f"/sub/{second.token}"]
    await say(session, api, settings, telegram, "/adduser @alice_test")
    await say(session, api, settings, telegram, "/links", ALICE, "alice_test")
    denied = await say(session, api, settings, telegram, f"/removeuser {legacy.id}", ALICE)
    assert "owner-only" in denied
    for url in legacy_urls:
        assert (await client.get(url)).status_code == 200
    removed = await say(session, api, settings, telegram, f"/removeuser {legacy.id}")
    assert "access withdrawn everywhere" in removed.lower()
    for url in legacy_urls:
        assert (await client.get(url)).status_code == 404
    assert await session.get(TelegramAccount, legacy.id) is None
    assert "1 / 15" in await say(session, api, settings, telegram, "/links", ALICE)


async def test_empty_user_inventory_is_explicit(session, api, settings, telegram):
    listed = await say(session, api, settings, telegram, "/users")
    assert "Users (0):" in listed
    assert "No users yet" in listed
    assert not list(await session.scalars(select(User)))


async def test_connecting_existing_user_preserves_links_limits_and_numeric_binding(
    session, api, settings, telegram, client
):
    person = await users.create_user(session, nickname="existing person")
    await links.set_limit(session, person.id, 2)
    await links.create_link(session, person.id, label="laptop")
    original = await links.list_links(session, person.id)
    original_ids = {link.id for link in original}
    original_urls = {f"{settings.public_base_url}/sub/{link.token}" for link in original}
    listing = await say(session, api, settings, telegram, "/users")
    assert f"/connectuser {person.id} @username" in listing
    command = f"/connectuser {person.id} @Alice_test"
    assert "Connected @alice_test to existing person" in await say(
        session, api, settings, telegram, command
    )
    assert len(list(await session.scalars(select(User)))) == 1
    assert "Connected" in await say(session, api, settings, telegram, command)
    account = await session.get(TelegramAccount, person.id)
    assert account.telegram_id is None
    owned = await say(session, api, settings, telegram, "/links", ALICE, "ALICE_test")
    assert "2 / 2" in owned
    assert set(link_ids(owned)) == original_ids
    assert set(urls(owned)) == original_urls
    for url in original_urls:
        assert (await client.get(url)).status_code == 200
    assert "Connected" in await say(session, api, settings, telegram, command)
    assert (await session.get(TelegramAccount, person.id)).telegram_id == ALICE
    assert set(link_ids(await say(
        session, api, settings, telegram, "/links", ALICE, "changed_name"
    ))) == original_ids
    assert await say(session, api, settings, telegram, "/links", BOB, "alice_test") == ""
    assert "limit of 2" in await say(session, api, settings, telegram, "/addlink extra", ALICE)


@pytest.mark.parametrize("bound", [False, True])
async def test_connect_refuses_to_replace_or_move_an_existing_telegram_account(
    session, api, settings, telegram, bound
):
    first = await users.create_user(session, nickname="first")
    second = await users.create_user(session, nickname="second")
    first_id, second_id = first.id, second.id
    await say(session, api, settings, telegram, f"/connectuser {first_id} @alice_test")
    if bound:
        await say(session, api, settings, telegram, "/links", ALICE, "alice_test")
    moved = await say(
        session, api, settings, telegram, f"/connectuser {second_id} @alice_test"
    )
    assert "already connected to another user" in moved
    replaced = await say(
        session, api, settings, telegram, f"/connectuser {first_id} @bob_test"
    )
    assert "already has a Telegram account" in replaced
    account = await session.get(TelegramAccount, first_id)
    assert account.username == "alice_test"
    assert account.telegram_id == (ALICE if bound else None)
    assert await session.get(TelegramAccount, second_id) is None


async def test_connect_refuses_revoked_missing_and_owner_accounts(
    session, api, settings, telegram
):
    retired = await users.create_user(session, nickname="retired")
    retired_id = retired.id
    await revocation.revoke_user(session, user_id=retired_id)
    assert "revoked" in await say(
        session, api, settings, telegram, f"/connectuser {retired_id} @alice_test"
    )
    assert "no such user" in await say(
        session, api, settings, telegram, "/connectuser missing @alice_test"
    )
    await say(session, api, settings, telegram, "/links")
    owner = await session.scalar(select(TelegramAccount))
    owner_user_id = owner.user_id
    assert "already has a Telegram account" in await say(
        session, api, settings, telegram, f"/connectuser {owner_user_id} @alice_test"
    )
    assert (await session.get(TelegramAccount, owner_user_id)).telegram_id == OWNER
    assert await session.get(TelegramAccount, retired_id) is None


@pytest.mark.parametrize("argument", ["", "id", "id @a @b", "id @bad-name", "id name"])
async def test_invalid_connect_never_creates_a_user(session, api, settings, telegram, argument):
    answer = await say(session, api, settings, telegram, "/connectuser " + argument)
    assert "username" in answer
    assert not list(await session.scalars(select(User)))


async def test_concurrent_connections_cannot_replace_each_other(app, session):
    person = await users.create_user(session, nickname="existing")
    async def connect(handle):
        async for other in app.state.database.session():
            try:
                await telegram_accounts.connect(other, person.id, handle)
                return True
            except Conflict:
                await other.rollback()
                return False
    results = await asyncio.gather(connect("alice_test"), connect("bob_test"))
    assert sum(results) == 1
    assert len(list(await session.scalars(select(TelegramAccount)))) == 1


async def test_two_accounts_cannot_claim_one_invitation(app, session):
    await telegram_accounts.admit(session, "alice_test")
    async def claim(sender):
        async for other in app.state.database.session():
            user, _ = await telegram_accounts.resolve(
                other, telegram_id=sender, handle="alice_test"
            )
            return user.id if user else None
    answers = await asyncio.gather(claim(ALICE), claim(BOB))
    assert sum(value is not None for value in answers) == 1


async def test_link_change_rate_is_bounded_and_recovers(
    session, api, settings, telegram, monkeypatch
):
    now = [1000.0]
    monkeypatch.setattr(telegram_bot, "monotonic", lambda: now[0])
    await say(session, api, settings, telegram, "/adduser @alice_test")
    first = await say(session, api, settings, telegram, "/links", ALICE, "alice_test")
    command = f"/removelink {link_ids(first)[0]}"
    for _ in range(telegram_bot.LINK_CHANGES_PER_MINUTE):
        await say(session, api, settings, telegram, command, ALICE)
    reply = await say(session, api, settings, telegram, "/addlink next", ALICE)
    assert "Too many link changes" in reply
    now[0] += 61
    assert "next" in await say(session, api, settings, telegram, "/addlink next", ALICE)


async def test_link_push_and_failed_withdrawal_are_reported_without_node_details(
    session, api, settings, telegram, client, reality_params, accepting_nodes
):
    from .test_adding_a_user_reaches_the_nodes import a_serving_node

    node_id = await a_serving_node(
        client, reality_params, name="private-node-name", address="192.0.2.71"
    )
    await say(session, api, settings, telegram, "/adduser @alice_test")
    first = await say(session, api, settings, telegram, "/links", ALICE, "alice_test")
    added = await say(session, api, settings, telegram, "/addlink laptop", ALICE)
    assert "Link ready" in added
    credentials = list((await session.scalars(select(Credential))).unique())
    assert len(credentials) == 2
    assert credentials[0].subject != credentials[1].subject
    node = await session.get(Node, node_id)
    node.ssh_private_key = None
    await session.commit()
    removed = await say(
        session, api, settings, telegram, f"/removelink {link_ids(first)[0]}", ALICE
    )
    assert "not confirmed" in removed
    assert "private-node-name" not in removed
    assert (await client.get(urls(first)[0])).status_code == 404
    assert (await client.get(urls(added)[0])).status_code == 200
    denied = await say(session, api, settings, telegram, "/removeuser @alice_test")
    assert "private-node-name" in denied
    assert "earlier link withdrawals" in denied
    assert (await client.get(urls(added)[0])).status_code == 404


def test_simultaneous_link_change_reservations_consume_distinct_slots(monkeypatch):
    monkeypatch.setattr(telegram_bot, "monotonic", lambda: 10.0)
    monkeypatch.setattr(telegram_bot, "_link_changes", {})
    slots = [telegram_bot._reserve_link_change("user")
             for _ in range(telegram_bot.LINK_CHANGES_PER_MINUTE)]
    assert None not in slots
    assert len(set(slots)) == len(slots)
    assert telegram_bot._reserve_link_change("user") is None
