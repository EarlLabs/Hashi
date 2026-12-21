"""Fixed operations inside the disposable M44 control container."""

import asyncio
import base64
import json
import logging
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

import httpx

STATE = Path("/tmp/m44-stand")
HOSTS = {"entry": "192.88.99.11", "shared": "192.88.99.12", "private": "192.88.99.13"}
PORTS = {
    "ordinary": ("entry", 8443),
    "xhttp": ("entry", 8444),
    "dedicated": ("entry", None),
    "direct": ("private", 8443),
}


async def request(api, method, path, **kwargs):
    response = await api.request(method, path, **kwargs)
    if not (response.is_success or (path == "/panel/login" and response.status_code == 303)):
        raise RuntimeError
    return response


async def probe_subjects():
    from sqlalchemy import select

    from control.app.crypto import SecretBox
    from control.app.db import Database
    from control.app.models import ProbeCredential
    from control.app.models.base import bind_secret_box
    from control.app.settings import Settings

    settings = Settings()
    bind_secret_box(SecretBox(settings.secret_key))
    db = Database(settings.database_url)
    try:
        async for session in db.session():
            subjects = set(
                await session.scalars(
                    select(ProbeCredential.subject).where(ProbeCredential.placed_at.is_not(None))
                )
            )
            if len(subjects) != 4:
                raise RuntimeError
            return subjects
    finally:
        await db.dispose()


async def provision(api):
    if (await request(api, "GET", "/api/nodes")).json():
        raise RuntimeError
    STATE.mkdir(mode=0o700)
    ready = Path("/tmp/m44-ssh-ready")
    async with asyncio.timeout(30):
        while not ready.exists():
            await asyncio.sleep(0.1)
    ssh = json.loads(ready.read_text())
    ready.unlink()
    ids = {}
    for role, address in HOSTS.items():
        record = await request(
            api,
            "POST",
            "/api/nodes",
            json={
                "name": role,
                "address": address,
                "resolver": HOSTS["shared"],
                "location_label": role,
                **ssh[role],
            },
        )
        ids[role] = record.json()["id"]
        if role == "shared":
            continue
        names = ["vless-reality", "vless-xhttp"] if role == "entry" else ["vless-reality"]
        for idx, name in enumerate(names):
            row = await request(
                api,
                "POST",
                f"/api/nodes/{ids[role]}/transports",
                json={
                    "transport_name": name,
                    "params": {
                        "port": 8443 + idx,
                        "decoy_host": "192.88.99.21",
                        "decoy_port": 443,
                        "server_names": ["stand.invalid"],
                    },
                },
            )
            if role == "entry" and idx == 0:
                ids["template"] = row.json()["id"]
    (STATE / "ids").write_text(json.dumps(ids))


async def check_privacy(api):
    users = (await request(api, "GET", "/api/users")).json()
    banned = {b"192.88.99.20", b"vless://"}
    paths = set()
    for user in users:
        links = (await request(api, "GET", f"/api/users/{user['id']}/links")).json()
        paths.update(urlsplit(item["url"]).path for item in links)
    uris = [p.read_text() for p in STATE.glob("remembered-*")]
    banned.update(path.rsplit("/", 1)[-1].encode() for path in paths)
    for nickname in ("assigned", "ordinary", "later", "later-link"):
        path = await subscription_path(api, nickname)
        banned.add(path.rsplit("/", 1)[-1].encode())
        document = await fetch_document(path)
        uris.extend(base64.b64decode(document).decode().splitlines())
    banned.update(urlsplit(uri).username.encode() for uri in uris)
    banned.update(subject.encode() for subject in await probe_subjects())
    if any(any(value in line for value in banned) for line in sys.stdin.buffer):
        raise RuntimeError


async def inspect_nodes(api, ids):
    users = (await request(api, "GET", "/api/users")).json()
    (owner,) = [u["id"] for u in users if u["nickname"] == "assigned"]
    for role, value in (("shared", owner), ("private", "missing")):
        refused = await api.post(f"/panel/nodes/{ids[role]}/owner", data={"owner": value})
        if refused.status_code != 422:
            raise RuntimeError
    screen = (await request(api, "GET", "/panel/nodes/table")).text
    if not all(
        label in screen for label in ("private direct — applied", "private via entry — applied")
    ):
        raise RuntimeError
    probes = await probe_subjects()
    for user in users:
        document = await subscription_document(api, user["nickname"])
        subjects = {
            urlsplit(uri).username for uri in base64.b64decode(document).decode().splitlines()
        }
        if not subjects or subjects & probes:
            raise RuntimeError


async def scalar(statement):
    from control.app.db import Database
    from control.app.settings import Settings

    db = Database(Settings().database_url)
    try:
        async for session in db.session():
            return (await session.execute(statement)).scalar_one()
    finally:
        await db.dispose()


async def establish_hop(api, ids, action, transport="amneziawg"):
    from health_nodes import hop_params

    role, idx = ("shared", 1) if action == "shared" else ("private", 2)
    near, far = f"10.61.{idx}.1/24", f"10.61.{idx}.2/24"
    params = {
        "entry_node_id": ids["entry"],
        "leaf_node_id": ids[role],
        "transport_name": "amneziawg",
        "entry_params": hop_params(near, far, 51820 + idx),
        "leaf_params": hop_params(far, near, 51820 + idx),
    }
    if transport != "amneziawg":
        params.update(
            transport_name=transport,
            entry_params={},
            leaf_params={
                "port": 18447,
                "decoy_host": "192.88.99.21",
                "decoy_port": 443,
                "server_names": ["stand.invalid"],
            },
        )
    if action == "dedicated":
        params.update(dedicated=True, template_id=ids["template"])
    hop = await request(api, "POST", "/api/hops", json=params)
    if action == "dedicated":
        from sqlalchemy import select

        from control.app.models import NodeTransport

        row = await scalar(
            select(NodeTransport.params).where(
                NodeTransport.node_id == ids["entry"],
                NodeTransport.bound_hop_id == hop.json()["entry"]["id"],
            )
        )
        name = hop.json()["entry"]["config_name"]
        if transport == "amneziawg":
            if not re.fullmatch(r"[a-z0-9-]{1,15}", name):
                raise ValueError
            Path("/run/m44-jobs/entry/dedicated-interface").write_text(name + "\n")
        (STATE / "listener-port").write_text(str(int(row["port"])))


async def subscription_path(api, nickname):
    if nickname == "later-link":
        return (STATE / "later-link").read_text()
    if nickname not in {"assigned", "ordinary", "later"}:
        raise ValueError
    receipt = STATE / f"primary-{nickname}"
    if not receipt.exists():
        users = (await request(api, "GET", "/api/users")).json()
        (uid,) = [u["id"] for u in users if u["nickname"] == nickname]
        info = (await request(api, "GET", f"/api/users/{uid}/subscription")).json()
        path = urlsplit(info["url"]).path
        if not path.startswith("/sub/"):
            raise ValueError
        with receipt.open("x") as stream:
            stream.write(path)
    return receipt.read_text()


async def subscription_document(api, nickname):
    return await fetch_document(await subscription_path(api, nickname))


async def fetch_document(path):
    if not path.startswith("/sub/"):
        raise ValueError
    async with httpx.AsyncClient(base_url="http://127.0.0.1:8000", trust_env=False) as subscriber:
        return (await request(subscriber, "GET", path)).content


async def route_uris(api, nickname):
    try:
        document = await subscription_document(api, nickname)
    except Exception:
        raise SystemExit("M44_SUBSCRIPTION_FETCH") from None
    return [
        urlsplit(line)
        for line in base64.b64decode(document.strip(), validate=True).decode().splitlines()
    ]


async def select_route(api, action, nickname, route):
    if nickname not in {"assigned", "ordinary", "later", "later-link"} or route not in PORTS:
        raise ValueError
    cache = STATE / f"remembered-{nickname}-{route}"
    if action == "stale":
        sys.stdout.write(cache.read_text())
        return
    entries = await route_uris(api, nickname)
    borrowed = None
    if action == "denied":
        (borrowed,) = [
            uri.username
            for uri in entries
            if (uri.hostname, uri.port) == (HOSTS["entry"], PORTS["ordinary"][1])
        ]
        entries = await route_uris(api, "assigned")
    if action == "denied" and not borrowed:
        raise ValueError
    role, port = PORTS[route]
    if port is None:
        port = int((STATE / "listener-port").read_text())
    matches = [uri for uri in entries if (uri.hostname, uri.port) == (HOSTS[role], port)]
    if action == "missing":
        if matches or not any(
            (uri.hostname, uri.port) == (HOSTS["entry"], PORTS["ordinary"][1]) for uri in entries
        ):
            raise RuntimeError
        return
    (uri,) = matches
    if uri.scheme != "vless" or not uri.username:
        raise ValueError
    if borrowed:
        uri = uri._replace(netloc=f"{borrowed}@{uri.hostname}:{port}")
    if action == "remember":
        for other in ("ordinary", "later", "later-link"):
            saved = STATE / f"remembered-{other}-{route}"
            if (
                other != nickname
                and saved.exists()
                and urlsplit(saved.read_text()).username == uri.username
            ):
                raise RuntimeError
        cache.write_text(uri.geturl())
    else:
        sys.stdout.write(uri.geturl())


async def check_tcp_health(entry_id, expected):
    from datetime import UTC, datetime

    from private_ssh import JOBS, reading
    from sqlalchemy import select

    from control.app.crypto import SecretBox
    from control.app.db import Database
    from control.app.models import Node, NodeTransport, TransportPurpose
    from control.app.models.base import bind_secret_box
    from control.app.services import health_checks
    from control.app.services.prober import TunnelAnswer
    from control.app.settings import Settings

    class StandProber:
        async def tunnel(self, request):
            if request.fetch_url != "http://192.88.99.20:18044/":
                raise ValueError
            status, result = await reading(JOBS / "private", "tcp-probe", request.content)
            if status:
                raise RuntimeError
            return TunnelAnswer(*json.loads(result))

    settings = Settings(probe_fetch_url="http://192.88.99.20:18044/", health_connect_timeout=1)
    bind_secret_box(SecretBox(settings.secret_key))
    database = Database(settings.database_url)
    try:
        async for session in database.session():
            ends = await session.execute(
                select(NodeTransport.config_name, NodeTransport.hop_machine_id.is_not(None)).where(
                    NodeTransport.node_id == entry_id,
                    NodeTransport.purpose == TransportPurpose.RELAY_ENTRY,
                )
            )
            pairs = list(ends)
            if sorted(tcp for _, tcp in pairs) != [False, True]:
                raise RuntimeError
            wanted = sorted((name, expected if tcp else "pass") for name, tcp in pairs)
            report = await health_checks.run_node_checks(
                session,
                await session.get(Node, entry_id),
                settings=settings,
                prober=StandProber(),
                now=datetime.now(UTC),
            )
            if sorted(
                (r.transport, r.outcome.value) for r in report.results
                if r.check == health_checks.Check.HOP
            ) != wanted:
                raise RuntimeError
    finally:
        await database.dispose()


async def run(action, args):
    async with httpx.AsyncClient(
        base_url="http://127.0.0.1:8000", trust_env=False, timeout=120
    ) as api:
        await request(
            api,
            "POST",
            "/panel/login",
            data={"username": "owner", "password": "e2e-operator-password"},
        )
        if action == "nodes":
            return await provision(api)
        ids = json.loads((STATE / "ids").read_text())
        if action == "user":
            await request(api, "POST", "/api/users", json={"nickname": args[0]})
            return
        if action in {"assign", "later-link"}:
            users = (await request(api, "GET", "/api/users")).json()
            if action == "later-link":
                if (STATE / "later-link").exists():
                    return
                (uid,) = [u["id"] for u in users if u["nickname"] == "ordinary"]
                reply = await request(
                    api, "POST", f"/api/users/{uid}/links", json={"label": "later"}
                )
                with (STATE / "later-link").open("x") as stream:
                    stream.write(urlsplit(reply.json()["url"]).path)
                return
            choice = args[0]
            if choice != "everyone":
                (choice,) = [u["id"] for u in users if u["nickname"] == choice]
            await request(
                api,
                "POST",
                f"/panel/nodes/{ids['private']}/owner",
                data={"owner": choice},
                headers={"HX-Request": "true"},
            )
            return
        if action in {"audit-before", "audit-after"}:
            from sqlalchemy import text

            fingerprint = await scalar(
                text(
                    "SELECT md5(coalesce(jsonb_agg(to_jsonb(a) ORDER BY a.id)::text, '[]')) "
                    "FROM audit_entries a"
                )
            )
            checkpoint = STATE / "audit-fingerprint"
            if action == "audit-before":
                checkpoint.write_text(fingerprint)
            elif checkpoint.read_text() != fingerprint:
                raise SystemExit("M44_AUDIT_CHANGED")
            return
        if action == "client-document" and not args:
            sys.stdout.buffer.write(await subscription_document(api, "assigned"))
            return
        if action == "privacy":
            return await check_privacy(api)
        if action == "inspect":
            return await inspect_nodes(api, ids)
        if action in {"shared", "dedicated"}:
            return await establish_hop(api, ids, action, *args)
        if action == "tcp-health":
            return await check_tcp_health(ids["entry"], args[0])
        if action == "identities":
            from sqlalchemy import select

            from control.app.crypto import SecretBox
            from control.app.models import NodeTransport
            from control.app.models.base import bind_secret_box
            from control.app.settings import Settings

            bind_secret_box(SecretBox(Settings().secret_key))
            machine = await scalar(
                select(NodeTransport.hop_machine_id).where(
                    NodeTransport.node_id == ids["entry"], NodeTransport.hop_machine_id.is_not(None)
                )
            )
            users = (await request(api, "GET", "/api/users")).json()
            if {user["nickname"] for user in users} != {"assigned", "ordinary"}:
                raise RuntimeError
            for user in users:
                entries = await route_uris(api, user["nickname"])
                if not entries or any(machine in uri.geturl() for uri in entries):
                    raise RuntimeError
            return
        if action == "routing":
            for which, address in (
                ("always", "127.0.0.1"),
                ("always", HOSTS["private"]),
                ("always", "192.88.99.20"),
                ("never", "192.88.99.20"),
            ):
                await request(
                    api, "POST", "/panel/routing/entries", data={"which": which, "value": address}
                )
            await request(
                api,
                "POST",
                f"/panel/nodes/{ids['entry']}/direct",
                data={"on": "on", "resolver": "192.88.99.21"},
            )
            return
        if action == "apply":
            for role in ("shared", "private", "entry"):
                await request(api, "POST", f"/api/nodes/{ids[role]}/apply")
            return
        if action in {"public-refresh", "restricted-refresh"}:
            for nickname in ("assigned", "ordinary", "later", "later-link"):
                entries = await route_uris(api, nickname)
                endpoints = {(uri.hostname, uri.port) for uri in entries}
                private = {
                    (HOSTS["private"], PORTS["direct"][1]),
                    (HOSTS["entry"], int((STATE / "listener-port").read_text())),
                }
                expected = (
                    private if action == "public-refresh" or nickname == "assigned" else set()
                )
                if (
                    endpoints & private != expected
                    or (HOSTS["entry"], PORTS["ordinary"][1]) not in endpoints
                ):
                    raise RuntimeError
            return
        if action in {"link", "denied", "remember", "stale", "missing"}:
            return await select_route(api, action, *args)
        raise ValueError


if __name__ == "__main__":
    try:
        if os.environ.get("M44_PRIVATE_CONTROL") != "1" or not os.path.ismount(
            "/run/m44-jobs/entry"
        ):
            raise RuntimeError
        os.umask(0o077)
        logging.disable(logging.CRITICAL)
        args = sys.stdin.readline().split() if sys.argv[1:] == ["measure"] else sys.argv[1:]
        asyncio.run(run(args[0], args[1:]))
    except Exception:
        raise SystemExit(
            "M44_ROUTE_SELECTION" if sys.argv[1:] == ["measure"] else "M44_CONTROL"
        ) from None
