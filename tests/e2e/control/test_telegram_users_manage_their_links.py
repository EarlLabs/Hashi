"""Approved Telegram users manage isolated links through the deployed poller.

WHAT: owner admission/removal, account binding, personal CRUD and limits.
WHY: dispatcher tests alone do not prove the bot process migrates and routes updates.
HOW: real control/database/delivery with the stand's fake Telegram HTTP endpoint.
"""

import re
import uuid

import httpx
import pytest

from .test_the_owner_adds_a_user_from_telegram import logged_in, replies_after, sent


@pytest.fixture
async def telegram(telegram_url):
    async with httpx.AsyncClient(base_url=telegram_url, timeout=30) as client:
        yield client


async def command(telegram, owner, sender, text, username=None):
    before = len(await sent(telegram))
    message = {
        "message_id": 1, "date": 1_700_000_000,
        "from": {"id": sender, "is_bot": False, "first_name": "Test"},
        "chat": {"id": sender, "type": "private"}, "text": text,
    }
    if username:
        message["from"]["username"] = username
    assert (await telegram.post("/_test/updates", json={"message": message})).status_code == 200
    # Polling is serial. This owner reply is a barrier even for intentionally silent users.
    assert (await telegram.post("/_test/updates", json={
        "from_id": owner, "text": "/help",
    })).status_code == 200
    barrier = "Everything else is on the panel."
    replies = await replies_after(
        telegram, before,
        until=lambda rows: any(row["chat_id"] == owner and barrier in row["text"] for row in rows),
    )
    return "\n".join(
        row["text"] for row in replies if row["chat_id"] == sender and barrier not in row["text"]
    )


def link_ids(text):
    return re.findall(r"/removelink ([0-9a-f-]{36})", text)


def paths(text):
    return re.findall(r"https?://[^\s/]+(/sub/[^\s?]+)", text)


async def test_approved_users_and_owner_manage_their_links(telegram, telegram_owner_id, client):
    owner = telegram_owner_id
    sender = 2**40 + int(uuid.uuid4().hex[:8], 16)
    stranger = sender + 1
    handle = "test_" + uuid.uuid4().hex[:12]
    operator = await logged_in(client)
    reply = await command(telegram, owner, owner, f"/adduser @{handle}")
    assert "Approved" in reply
    inventory = (await operator.get("/api/users")).json()
    user_id = next(user["id"] for user in inventory if user["nickname"] == f"@{handle}")
    cleanup = [user_id]
    try:
        first = await command(telegram, owner, sender, "/links", handle.upper())
        assert "1 / 5" in first
        assert len(link_ids(first)) == 1
        assert (await client.get(paths(first)[0])).status_code == 200
        changed = await operator.patch(f"/api/users/{user_id}", json={"link_limit": 2})
        assert changed.status_code == 200
        added = await command(telegram, owner, sender, "/addlink laptop")
        assert "laptop" in added and len(link_ids(added)) == 1
        assert "limit of 2" in await command(telegram, owner, sender, "/addlink extra")
        assert "2 / 2" in await command(telegram, owner, sender, "/links", "new_username")
        assert await command(telegram, owner, stranger, "/links", handle) == ""
        assert "owner-only" in await command(telegram, owner, sender, "/users")
        own = await command(telegram, owner, owner, "/links")
        assert link_ids(own)
        denied = await command(telegram, owner, sender, f"/removelink {link_ids(own)[0]}")
        assert "No such link" in denied
        await command(telegram, owner, sender, f"/removelink {link_ids(first)[0]}")
        assert (await client.get(paths(first)[0])).status_code == 404
        assert (await client.get(paths(added)[0])).status_code == 200
        await command(telegram, owner, owner, f"/removeuser @{handle}")
        assert await command(telegram, owner, sender, "/links", handle) == ""
        assert (await client.get(paths(added)[0])).status_code == 404
        renamed = "new_" + uuid.uuid4().hex[:12]
        assert await command(telegram, owner, sender, "/links", renamed) == ""
        assert "Approved" in await command(telegram, owner, owner, f"/adduser @{renamed}")
        inventory = (await operator.get("/api/users")).json()
        cleanup.extend(user["id"] for user in inventory if user["nickname"] == f"@{renamed}")
        fresh = await command(telegram, owner, sender, "/links", renamed)
        assert "1 / 5" in fresh
        assert (await client.get(paths(fresh)[0])).status_code == 200
        assert (await client.get(paths(first)[0])).status_code == 404
        assert (await client.get(paths(added)[0])).status_code == 404
        assert await command(telegram, owner, stranger, "/links", handle) == ""
    finally:
        for cleanup_id in cleanup:
            assert (await operator.post(f"/api/users/{cleanup_id}/revoke")).status_code == 200
