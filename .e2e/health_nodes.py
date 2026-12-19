"""Disposable Reality nodes with local SSH, TLS decoys and an AmneziaWG hop."""

import asyncio
import base64
import datetime
import json
import os
import shlex
import socket
from ipaddress import IPv4Address, ip_interface
from pathlib import Path
from urllib.parse import urlsplit

import asyncssh
import httpx

ROOT = Path("/tmp/m43-watch")
HOST = "127.0.0.1"


async def prepare_hop(ends, fetch_port, measurement, entry_tunnel, leaf_target):
    from control.app.db import Database
    from control.app.models import NodeTransport
    from control.app.services import relay
    from control.app.settings import Settings

    database = Database(Settings().database_url)
    try:
        async for session in database.session():
            for role in ("entry", "leaf"):
                end = await session.get(NodeTransport, ends[role]["id"])
                peer = await relay.peer_of(session, end)
                text = relay.render_end(end, peer)
                # Install only the measurement route in the fixture network namespace.
                lines = [
                    line
                    for line in text.splitlines()
                    if line.partition("=")[0].strip().lower()
                    not in {"table", "preup", "postup", "predown", "postdown", "dns"}
                ]
                lines.insert(lines.index("[Interface]") + 1, "Table = off")
                (ROOT / f"{role}.conf").write_text("\n".join(lines) + "\n")
            (ROOT / "hop.json").write_text(
                json.dumps(
                    {
                        "fetch_port": fetch_port,
                        "measurement": measurement,
                        "entry_tunnel": entry_tunnel,
                        "leaf_target": leaf_target,
                    }
                )
            )
    finally:
        await database.dispose()


def hop_params(address, peer, port):
    return {
        "port": port,
        "tunnel_address": address,
        "peer_tunnel_address": peer,
        "mtu": 1280,
        "junk_packet_count": 4,
        "junk_packet_min_size": 40,
        "junk_packet_max_size": 80,
        "init_packet_magic_header": 1020327352,
        "response_packet_magic_header": 2060487442,
        "underload_packet_magic_header": 3679305607,
        "transport_packet_magic_header": 1436947798,
    }


def measurement_server(inbound, host, port):
    """Dispatch only the configured measurement to its actual destination."""
    match = {
        "type": "field",
        "network": "tcp",
        "port": str(port),
        "inboundTag": [inbound["tag"]],
        "outboundTag": "measurement",
    }
    return {
        "log": {"loglevel": "none"},
        "inbounds": [inbound],
        "outbounds": [
            {"tag": "deny", "protocol": "blackhole"},
            {"tag": "measurement", "protocol": "freedom"},
        ],
        "routing": {
            "domainStrategy": "AsIs",
            "rules": [
                {**match, "ip": [f"{host}/32"]},
                {**match, "domain": [f"full:{host}"]},
            ],
        },
    }


async def install_transport(node_id, row_id, user_id, role, target_host, target_port):
    from control.app.crypto import SecretBox
    from control.app.db import Database
    from control.app.models import NodeTransport, User
    from control.app.models.base import bind_secret_box
    from control.app.services import apply, nodes, probe_credentials, users
    from control.app.settings import Settings

    settings = Settings()
    bind_secret_box(SecretBox(settings.secret_key))
    apply.bind_settings(settings)
    database = Database(settings.database_url)
    try:
        async for session in database.session():
            node = await nodes.get_node(session, node_id)
            row = await session.get(NodeTransport, row_id)
            await users.grant_on(session, await session.get(User, user_id), [row])
            probe = await probe_credentials.ensure(session, row)
            config = json.loads((await apply.render_for_node(session, node))[row.config_name])
            inbound = config["inbounds"][0]
            config = measurement_server(inbound, target_host, target_port)
            pending = ROOT / f"{role}.pending"
            pending.write_text(json.dumps(config))
            pending.rename(ROOT / f"{role}.json")
            async with asyncio.timeout(90):
                while not (ROOT / f"{role}.started").exists():
                    await asyncio.sleep(0.1)
            async with asyncio.timeout(30):
                while True:
                    try:
                        _, writer = await asyncio.open_connection(node.address, row.params["port"])
                        writer.close()
                        await writer.wait_closed()
                        break
                    except OSError:
                        await asyncio.sleep(0.2)
            probe.placed_at = datetime.datetime.now(datetime.UTC)
            await session.commit()
            return probe.subject
    finally:
        await database.dispose()


async def measure_exit(reader, writer):
    try:
        await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
        body = writer.get_extra_info("peername")[0].encode("ascii")
        writer.write(f"HTTP/1.0 200 OK\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
        await writer.drain()
    finally:
        writer.close()


async def serve():
    ROOT.mkdir(mode=0o700, exist_ok=False)
    os.umask(0o077)
    async with httpx.AsyncClient(base_url="http://127.0.0.1:8000", trust_env=False) as api:
        login = await api.post(
            "/panel/login", data={"username": "owner", "password": "e2e-operator-password"}
        )
        if (
            login.status_code != 303
            or (await api.get("/api/nodes")).json() != []
            or (await api.get("/api/users")).json() != []
        ):
            raise RuntimeError("an empty acceptance stand is required")
        from control.app.settings import Settings

        settings = Settings()
        decoy = urlsplit(os.environ["M43_DECOY_URL"])
        url = urlsplit(settings.probe_fetch_url or "")
        if not url.hostname or not url.port or not settings.prober_url:
            raise RuntimeError("configure the disposable prober and local fetch URL")
        measurement = str(IPv4Address(url.hostname))
        fetch_endpoint = await asyncio.start_server(measure_exit, "control", url.port)
        leaf_endpoint = await asyncio.start_server(measure_exit, "control", 0)
        leaf_target = leaf_endpoint.sockets[0].getsockname()[1]
        near, far = os.environ["M43_ENTRY_TUNNEL"], os.environ["M43_LEAF_TUNNEL"]
        entry_tunnel = str(ip_interface(near).ip)
        hop_port = fetch_endpoint.sockets[0].getsockname()[1]

        hop_name = None

        async def hop_command(process):
            fields = {"latest-handshakes": slice(0, 1), "transfer": slice(1, 3)}
            argv = shlex.split(process.command or "")
            prefix = [
                "cd",
                "/opt/hashi",
                "&&",
                "docker",
                "compose",
                "exec",
                "-T",
                hop_name,
                "awg",
                "show",
                hop_name,
            ]
            if not argv or argv[:-1] != prefix or argv[-1] not in fields:
                process.exit(1)
                return
            try:
                response = await api.get(f"http://m43-hop-entry:{url.port}/reading")
                response.raise_for_status()
                values = response.json()[fields[argv[-1]]]
                process.stdout.write("stand-peer " + " ".join(map(str, values)) + "\n")
            except httpx.HTTPError:
                process.exit(127)
                return
            process.exit(0)

        servers = {}
        ids = {}
        subjects = []
        synthetic = await api.post("/api/users", json={"nickname": "stand-fixture"})
        synthetic.raise_for_status()
        user_id = synthetic.json()["id"]
        for role in ("entry", "leaf"):
            key = asyncssh.generate_private_key("ssh-ed25519")
            pub = key.convert_to_public()

            class Server(asyncssh.SSHServer):
                def begin_auth(self, username, node=role):
                    if node == "leaf" and (ROOT / "drop-one").exists():
                        (ROOT / "drop-one").unlink()
                        raise asyncssh.PermissionDenied("stand refusal")
                    return True

                def public_key_auth_supported(self):
                    return True

                def validate_public_key(self, username, offered, allowed=pub):
                    return offered == allowed

            ssh = await asyncssh.create_server(
                Server, HOST, 0, server_host_keys=[key], process_factory=hop_command
            )
            with socket.socket() as reserve:
                reserve.bind((HOST, 0))
                port = reserve.getsockname()[1]
            created = await api.post(
                "/api/nodes",
                json={
                    "name": f"m43-{role}",
                    "address": f"m43-hop-{role}",
                    "location_label": role,
                    "resolver": socket.gethostbyname("control"),
                    "ssh_host": HOST,
                    "ssh_port": ssh.get_port(),
                    "ssh_private_key": key.export_private_key().decode(),
                },
            )
            created.raise_for_status()
            ids[role] = created.json()["id"]
            base = "/api/nodes/" + ids[role]
            response = await api.post(
                base + "/transports",
                json={
                    "transport_name": "vless-reality",
                    "params": {
                        "port": port,
                        "server_names": [decoy.hostname],
                        "decoy_host": decoy.hostname,
                        "decoy_port": decoy.port,
                    },
                },
            )
            response.raise_for_status()
            subject = await install_transport(
                ids[role],
                response.json()["id"],
                user_id,
                role,
                measurement,
                url.port,
            )
            subjects.append(subject)
            servers[role] = ssh
            if role == "leaf":
                ssh_port = ssh.get_port()
                leaf_server, leaf_key = Server, key
        established = await api.post(
            "/api/hops",
            json={
                "entry_node_id": ids["entry"],
                "leaf_node_id": ids["leaf"],
                "transport_name": "amneziawg",
                "entry_params": hop_params(near, far, hop_port),
                "leaf_params": hop_params(far, near, hop_port),
            },
        )
        established.raise_for_status()
        ends = established.json()
        hop_name = ends["entry"]["config_name"]
        await prepare_hop(ends, url.port, measurement, entry_tunnel, leaf_target)
        async with asyncio.timeout(90):
            while True:
                try:
                    reading = await api.get(f"http://m43-hop-entry:{url.port}/reading")
                    if reading.is_success and reading.json()[0]:
                        break
                    # Generate one packet before the watch starts measuring the link.
                    await api.get(f"http://m43-hop-entry:{url.port}/warmup")
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.5)
        for node_id in ids.values():
            active = await api.post(f"/api/nodes/{node_id}/state", json={"state": "active"})
            active.raise_for_status()
        subscription = await api.get(f"/api/users/{user_id}/subscription")
        subscription.raise_for_status()
        document = await api.get(urlsplit(subscription.json()["url"]).path)
        body = base64.b64decode(document.content).decode()
        entries = [urlsplit(line) for line in body.splitlines()]
        expected = {"m43-hop-entry", "m43-hop-leaf"}
        if (
            document.status_code != 200
            or len(entries) != 2
            or {e.hostname for e in entries if e.scheme == "vless"} != expected
            or any(subject in body for subject in subjects)
        ):
            raise RuntimeError("fixture subscription isolation failed")
        listing = await api.get("/api/users")
        table = await api.get("/panel/users/table")
        people = listing.json()
        counts = " ".join(table.text.split())
        if (
            len(people) != 1
            or "2 / 2" not in counts
            or f"1 / {people[0]['effective_link_limit']}" not in counts
        ):
            raise RuntimeError("fixture panel count failed")
        (ROOT / "ready").touch()
        while True:
            ssh = servers["leaf"]
            if (ROOT / "inside-stop").exists():
                leaf_endpoint.close()
                await leaf_endpoint.wait_closed()
            elif not leaf_endpoint.is_serving():
                leaf_endpoint = await asyncio.start_server(measure_exit, "control", leaf_target)
            if (ROOT / "ssh-stop").exists() and ssh is not None:
                ssh.close()
                await ssh.wait_closed()
                ssh = None
            elif not (ROOT / "ssh-stop").exists() and ssh is None:
                ssh = await asyncssh.create_server(
                    leaf_server, HOST, ssh_port, server_host_keys=[leaf_key]
                )
            servers["leaf"] = ssh
            await asyncio.sleep(0.1)


if __name__ == "__main__":
    try:
        asyncio.run(serve())
    except Exception as error:
        # Only the exception class can cross the fixture's diagnostics boundary.
        ROOT.joinpath("failed").write_text(type(error).__name__)
        raise SystemExit(1) from None
