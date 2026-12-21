"""Loopback-only SSH endpoints for the disposable node apply paths."""

import asyncio
import json
import logging
import os
import re
import uuid
from pathlib import Path

import asyncssh

from edge.bootstrap import delivery, delivery_site, node_stack
from edge.health.listening import LISTENING_SOCKETS

JOBS = Path("/run/m44-jobs")
HOST = "127.0.0.1"
BASE = f"cd {node_stack.NODE_ROOT} && docker compose "
INSPECT = BASE + f"ps -q | xargs -r docker inspect --format '{node_stack._INSPECT_FORMAT}'"


class Host(asyncssh.SSHServer):
    def __init__(self, public_key):
        self.public_key = public_key

    def begin_auth(self, username):
        return True

    def public_key_auth_supported(self):
        return True

    def validate_public_key(self, username, key):
        return username == "root" and key == self.public_key


async def reading(directory, verb, name=""):
    ident = uuid.uuid4().hex
    pending = directory / (ident + ".pending")
    reply = directory / (ident + ".reply")
    pending.write_text(json.dumps([verb, name]))
    pending.rename(directory / (ident + ".job"))
    async with asyncio.timeout(18):
        while not reply.exists():
            await asyncio.sleep(0.05)
    status, output = json.loads(reply.read_text())
    reply.unlink()
    return status, output


async def command(process, directory):
    line = process.command
    root = node_stack.NODE_ROOT
    conf = node_stack.CONFIG_DIR
    status, output = 0, ""
    try:
        if line == BASE + "up -d --remove-orphans":
            status, output = await reading(directory, "apply")
        elif line == INSPECT:
            status, output = await reading(directory, "inspect")
        elif line == LISTENING_SOCKETS:
            status, output = await reading(directory, "ports")
        elif match := re.fullmatch(
            re.escape(BASE)
            + r"exec -T ([a-z0-9-]+) awg show \1 (peers|latest-handshakes|transfer)",
            line,
        ):
            status, output = await reading(directory, match[2], match[1])
        elif line == f"test -d {delivery.DELIVERY_DIR}":
            status = 1
        elif line == "docker version --format '{{.Server.Version}}'":
            output = "stand"
        elif line not in {
            f"test -d {root} && test -w {root}",
            f"mkdir -p {conf} && chmod 700 {conf}",
            "timedatectl set-ntp true 2>/dev/null || systemctl start chronyd 2>/dev/null || true",
            "docker compose ls --all --quiet",
            delivery._REMOVE,
            delivery_site._REMOVE_SITE,
        }:
            status = 1
    except Exception:
        status, output = 1, ""
    process.stdout.write(output)
    process.exit(status)


async def serve():
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    records = {}
    servers = []
    for role in ("entry", "shared", "private"):
        directory = JOBS / role
        chroot = directory / "root"
        (chroot / node_stack.CONFIG_DIR.lstrip("/")).mkdir(parents=True)
        client_key = asyncssh.generate_private_key("ssh-ed25519")
        public = client_key.convert_to_public()
        server = await asyncssh.create_server(
            lambda k=public: Host(k),
            HOST,
            0,
            server_host_keys=[asyncssh.generate_private_key("ssh-ed25519")],
            sftp_factory=lambda chan, root=chroot: asyncssh.SFTPServer(
                chan, chroot=os.fsencode(root)
            ),
            process_factory=lambda proc, d=directory: command(proc, d),
        )
        servers.append(server)
        records[role] = {
            "ssh_host": HOST,
            "ssh_port": server.get_port(),
            "ssh_private_key": client_key.export_private_key().decode(),
        }
    tmp = Path("/tmp/m44-ssh-pending")
    tmp.write_text(json.dumps(records))
    tmp.rename("/tmp/m44-ssh-ready")
    await asyncio.Event().wait()


if __name__ == "__main__":
    try:
        if os.environ.get("M44_PRIVATE_CONTROL") != "1" or not os.path.ismount(
            "/run/m44-jobs/entry"
        ):
            raise RuntimeError
        asyncio.run(serve())
    except Exception:
        raise SystemExit("fixture SSH service stopped") from None
