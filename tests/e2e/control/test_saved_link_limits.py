"""L-4 exercises saved limits through the deployed panel, poller and delivery service."""

import asyncio
import logging
import os
import re
import subprocess
import uuid
from pathlib import Path

import httpx
import pytest

from ..conftest import API_HOST, API_PORT, PROJECT, TELEGRAM_PORT
from .test_telegram_users_manage_their_links import command, paths
from .test_the_owner_adds_a_user_from_telegram import logged_in


def require(condition, message):
    if not condition:
        pytest.fail(message, pytrace=False)


async def form(client, user=None, value=None):
    page = f"/panel/users/{user}/links" if user else "/panel/settings"
    action = f"/panel/users/{user}/link-limit" if user else page + "/link-limit"
    response = await client.get(page)
    require(response.status_code == 200, "limit form unavailable")
    if value is None:
        return response.text
    token = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    require(token, "missing session form token")
    saved = await client.post(action, data={"csrf_token": token[1], "link_limit": value})
    require(saved.status_code == 303, "panel refused limit edit")


def verify_restart_owner():
    owner = os.environ.get("M43_GATE_PROJECT", "")
    require(re.fullmatch(r"hashi-m43-[0-9a-f]{32}", owner), "missing stand reservation")
    lease = Path(__file__).resolve().parents[3] / ".e2e/artifacts/m43-owner"
    require((lease / "project").read_text().strip() == owner, "checkout reservation mismatch")
    guard = (lease / "guard").read_text().strip()
    require(re.fullmatch(r"[a-f0-9]{64}", guard), "invalid stand guard")

    def docker(*args):
        result = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=10)
        require(result.returncode == 0, "cannot verify local stand engine")
        return result.stdout.strip()

    endpoint = os.environ.get("DOCKER_HOST")
    if os.environ.get("DOCKER_CONTEXT") or not endpoint:
        endpoint = docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
    require(endpoint.startswith("unix:///"), "restart requires a local Docker endpoint")
    identity = docker("inspect", "--type", "container", "--format",
                      '{{.Name}}:{{index .Config.Labels "io.hashi.owner"}}', guard)
    require(identity == f"/hashi-m43-stand-lock:{owner}", "engine reservation mismatch")


@pytest.mark.skipif(os.environ.get("M46_RESTART_STAND") != "1", reason="requires owned stand")
async def test_saved_limits_after_control_restart(base_url, telegram_url, telegram_owner_id,
                                                 compose, caplog):
    """L-4: POST /panel/settings/link-limit and /panel/users/{user_id}/link-limit.

    LL-4 LL-5 LL-6 LL-7 LL-8 LL-9 LL-10: /addlink and GET /sub/{token}.
    """
    require(PROJECT == "hashi-e2e" and API_HOST == "127.0.0.1", "requires local e2e stand")
    verify_restart_owner()
    for service, internal, external in (("control", "8000", API_PORT),
                                        ("telegram", "8081", TELEGRAM_PORT)):
        port = compose("port", service, internal)
        require(port.returncode == 0 and port.stdout.strip() == f"127.0.0.1:{external}",
                "stand service does not own the expected loopback port")
    for logger in ("httpx", "httpcore"):
        caplog.set_level(logging.CRITICAL, logger=logger)
    owner = telegram_owner_id
    users = {}
    saved_paths = []
    async with (
        httpx.AsyncClient(base_url=base_url, timeout=60, trust_env=False) as client,
        httpx.AsyncClient(base_url=telegram_url, trust_env=False) as telegram,
    ):
        async def bot(sender, text, handle=None):
            try:
                return await command(telegram, owner, sender, text, handle)
            except Exception:
                pytest.fail("fake Telegram command failed", pytrace=False)

        async def provision(count):
            handle = "stand_" + uuid.uuid4().hex[:12]
            sender = 2**40 + int(uuid.uuid4().hex[:10], 16)
            users[handle] = None
            await bot(owner, f"/adduser @{handle}")
            inventory = (await client.get("/api/users")).json()
            user = next(row["id"] for row in inventory if row["nickname"] == f"@{handle}")
            users[handle] = user
            for i in range(1, count):
                response = await client.post(f"/api/users/{user}/links", json={"label": f"dev{i}"})
                require(response.status_code == 201, "device setup failed")
            listing = await bot(sender, "/links", handle)
            issued = set(paths(listing))
            require(len(issued) == count, "bot inventory incomplete")
            saved_paths.extend(issued)
            return user, sender

        async def delivery():
            for path in saved_paths:
                require(re.fullmatch(r"/sub/[A-Za-z0-9_-]+", path), "invalid delivery path")
                try:
                    status = (await client.get(path)).status_code
                except httpx.HTTPError:
                    pytest.fail("delivery unavailable", pytrace=False)
                require(status == 200, "issued link stopped working")

        await logged_in(client)
        original = re.search(r'id="default-limit"[^>]+value="(\d+)"', await form(client))[1]
        try:
            await form(client, value="5")
            first, a = await provision(5)
            second, b = await provision(3)
            await form(client, value="15")
            sixth = await bot(a, "/addlink sixth")
            require("Your links: 6 / 15" in sixth and len(set(paths(sixth))) == 1,
                    "sixth link failed")
            saved_paths.extend(paths(sixth))
            await form(client, second, "2")
            panel = await form(client, second)
            require("3 / 2" in panel and "<strong>over limit</strong>" in panel, "missing warning")
            refused = await bot(b, "/addlink fourth")
            require(refused == "Adding your link…\nYou have reached your limit of 2 active links."
                    "\nYour links: 3 / 2", "unexpected capacity refusal")
            await delivery()
            await form(client, second, "")
            fourth = await bot(b, "/addlink fourth")
            require("Your links: 4 / 15" in fourth and len(set(paths(fourth))) == 1, "clear failed")
            saved_paths.extend(paths(fourth))
            await form(client, first, "15")
            await form(client, value="17")

            def started():
                result = compose("exec", "-T", "control", "cat", "/proc/1/stat")
                require(result.returncode == 0, "cannot observe control process")
                return result.stdout.rsplit(")", 1)[1].split()[19]

            verify_restart_owner()
            before = started()
            require(compose("restart", "--no-deps", "control").returncode == 0, "restart failed")
            for _ in range(90):
                try:
                    if (await client.get("/panel/login")).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(1)
            require(started() != before, "control process did not restart")
            await logged_in(client)
            for user, sender, count, source in (
                (first, a, "6 / 15", "override"), (second, b, "4 / 17", "default")
            ):
                panel = await form(client, user)
                require(count in panel and f"active links ({source})" in panel, "panel state lost")
                require(f"Your links: {count}" in await bot(sender, "/links"), "bot state lost")
            await delivery()
        finally:
            try:
                await form(client, value=original)
            finally:
                failures = 0
                for handle, user in users.items():
                    try:
                        if user is None:
                            inventory = await client.get("/api/users")
                            inventory.raise_for_status()
                            user = next((row["id"] for row in inventory.json()
                                         if row["nickname"] == f"@{handle}"), None)
                        if user is not None:
                            response = await client.post(f"/api/users/{user}/revoke")
                            failures += response.status_code != 200
                    except (httpx.HTTPError, ValueError, KeyError):
                        failures += 1
                require(not failures, f"stand cleanup failed for {failures} test users")
