"""A fresh internal Compose project per run. No host sockets or shared databases."""

import base64
import json
import os
import runpy
import secrets
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import pytest
import yaml

from control.app.crypto import hash_password
from edge.bootstrap.node_stack import XRAY_IMAGE

ROOT = Path(__file__).resolve().parents[3]
PROBE = Path(__file__).with_name("panel_device_probe.py").read_text()
PANEL = "panel.example.test"
CONTROL = "hashi-e2e-control"
CADDY = "hashi-e2e-caddy"
OVERLAY = ROOT / "deploy/docker-compose.panel-mtls.yml"


def write_service_env_files(private, services):
    for name in ("db", "control"):
        path = private / f"{name}.env"
        entries = services[name].pop("environment")
        with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as out:
            for key, value in entries.items():
                # Single quotes keep the scrypt hash literal during Compose parsing.
                out.write(f"{key}='{value}'\n")
        services[name]["env_file"] = [str(path)]


def test_MT_7_stand_credentials_are_private(tmp_path):
    """MT-7 stand isolation: each service receives only its own literal credentials."""
    services = {
        "db": {"environment": {"DB": "fixture"}},
        "control": {"environment": {"HASH": "a$b"}},
    }
    write_service_env_files(tmp_path, services)
    for service, line in (("db", "DB='fixture'"), ("control", "HASH='a$b'")):
        path = tmp_path / f"{service}.env"
        assert services[service] == {"env_file": [str(path)]}
        assert path.stat().st_mode & 0o777 == 0o600
        assert path.read_text().splitlines() == [line]


def test_MT_1_MT_2_MT_3_MT_4_MT_5_MT_6_MT_7_MT_8_MT_9_panel_devices():
    """MT-1 MT-2 MT-3 MT-4 MT-5 MT-6 MT-7 MT-8 MT-9: exercise both listeners."""
    try:
        daemon = subprocess.run(["docker", "info"], capture_output=True, timeout=15)
    except subprocess.TimeoutExpired:
        pytest.skip("Docker daemon availability check timed out for the disposable M48 stand")
    except FileNotFoundError:
        pytest.skip("Docker CLI unavailable for the disposable M48 stand")
    if daemon.returncode:
        pytest.skip("Docker daemon unavailable for the disposable M48 stand")

    project = "mt48-" + uuid.uuid4().hex
    password = secrets.token_hex(24)
    db_pass = secrets.token_hex(24)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("COMPOSE_", "HASHI_"))}
    env["COMPOSE_PROJECT_NAME"] = project

    def run(category, args, data=None):
        proc = subprocess.run(args, input=data, capture_output=True, timeout=180, env=env, cwd=ROOT)
        if proc.returncode:
            pytest.fail(category, pytrace=False)
        return proc.stdout + proc.stderr if category == "shared listener logs" else proc.stdout

    services = {
        "db": {
            "image": "postgres:16.4-alpine",
            "environment": {
                "POSTGRES_PASSWORD": db_pass,
                "POSTGRES_DB": "fixture",
            },
            "healthcheck": {
                "test": ["CMD", "pg_isready", "-U", "postgres"],
                "interval": "1s",
                "timeout": "2s",
                "retries": 50,
            },
        },
        "control": {
            "image": CONTROL,
            "healthcheck": {
                "test": [
                    "CMD",
                    "python",
                    "-c",
                    "import socket; socket.create_connection(('127.0.0.1', 8000), 2).close()",
                ]
            },
            "depends_on": {"db": {"condition": "service_healthy"}},
            "environment": {
                "HASHI_OPERATOR_USERNAME": "owner",
                "HASHI_OPERATOR_PASSWORD_HASH": hash_password(password),
                "HASHI_SECRET_KEY": secrets.token_hex(32),
                "HASHI_PUBLIC_HOST": "sub.example.test",
                "HASHI_DATABASE_URL": f"postgresql+asyncpg://postgres:{db_pass}@db/fixture",
            },
        },
        "caddy": {
            "image": CADDY,
            "healthcheck": {
                "test": ["CMD", "wget", "-qO", "/dev/null", "http://127.0.0.1:2019/config/"]
            },
            "volumes": ["tls:/data"],
            "environment": {
                "HASHI_PUBLIC_HOST": "sub.example.test",
                "HASHI_PRIVATE_HOST": "127.0.0.2",
                "HASHI_PRIVATE_PORT": "9443",
                "HASHI_PUBLIC_TLS": "internal",
                "CADDY_ACME_EMAIL": "fixture@example.test",
            },
        },
    }
    # Count HTTP calls at the ASGI boundary without retaining request metadata.
    counter = """
from pathlib import Path
from fastapi import FastAPI
original = FastAPI.__call__
total = 0
async def counted(self, scope, receive, send):
    global total
    if scope["type"] == "http":
        total += 1
        Path("/tmp/mt48-count").write_text(str(total))
    return await original(self, scope, receive, send)
FastAPI.__call__ = counted
"""
    services["control"]["entrypoint"] = [
        "python",
        "-c",
        "import os, pathlib; p = pathlib.Path('/tmp/stand-hook'); p.mkdir(exist_ok=True); "
        + "p.joinpath('sitecustomize.py').write_text("
        + repr(counter)
        + "); "
        + "os.environ['PYTHONPATH'] = str(p); "
        + "os.execv('/usr/local/bin/entrypoint.sh', ['entrypoint.sh'])",
    ]
    for service in services.values():
        service["restart"] = "no"
        service["pull_policy"] = "never"
    daemon_checkout = os.environ.get("M48_DAEMON_CHECKOUT")
    public_parent = ROOT if daemon_checkout else Path("/tmp")
    with (
        tempfile.TemporaryDirectory(dir="/tmp") as private,
        tempfile.TemporaryDirectory(dir=public_parent, prefix=".mt48-public-") as public,
    ):
        private = Path(private)
        write_service_env_files(private, services)
        config = private / "stand.yaml"
        config.write_text(
            yaml.safe_dump(
                {
                    "services": services,
                    "volumes": {"tls": {}},
                    "networks": {"default": {"internal": True}},
                }
            )
        )
        compose = ["docker", "compose", "--env-file", "/dev/null", "-p", project, "-f", config]
        overlay = [*compose, "-f", OVERLAY]
        xray = project + "-xray"
        xray_created = False
        state = {}
        root = ""
        export_password = secrets.token_hex(32)

        def probe(mode, port=443, identity=b"", limit=2):
            payload = {
                **state,
                "root": root,
                "port": port,
                "mode": mode,
                "limit": limit,
                "identity": base64.b64encode(identity).decode(),
                "password": export_password,
                "login": {"username": "owner", "password": password},
            }
            return run(
                f"{mode} on fixture port {port}",
                [
                    "docker",
                    "run",
                    "--log-driver=none",
                    "--pull=never",
                    "--rm",
                    "-i",
                    "--network",
                    "container:" + caddy,
                    "--entrypoint",
                    "python",
                    CONTROL,
                    "-c",
                    PROBE,
                ],
                json.dumps(payload).encode(),
            )

        def denied(port, identity=b""):
            read = [*compose, "exec", "-T", "control", "cat", "/tmp/mt48-count"]
            before = int(run("request count", read))
            probe("deny", port, identity)
            assert int(run("request count", read)) == before

        def wait_ready():
            for _ in range(60):
                ready = subprocess.run(
                    [
                        *compose,
                        "exec",
                        "-T",
                        "caddy",
                        "wget",
                        "-qO",
                        "/dev/null",
                        "--no-check-certificate",
                        "https://127.0.0.1:9443/panel/login",
                    ],
                    capture_output=True,
                    env=env,
                    timeout=5,
                )
                if ready.returncode == 0:
                    return
                time.sleep(1)
            pytest.fail("private login readiness", pytrace=False)

        try:
            run("default startup", [*compose, "up", "-d"])
            caddy = run("Caddy identity", [*compose, "ps", "-q", "caddy"]).decode().strip()
            version = run("Caddy version", [*compose, "exec", "-T", "caddy", "caddy", "version"])
            assert version.startswith(b"v2.8.4 ")
            wait_ready()
            root = run(
                "stand trust",
                [
                    *compose,
                    "exec",
                    "-T",
                    "caddy",
                    "cat",
                    "/data/caddy/pki/authorities/local/root.crt",
                ],
            ).decode()
            state.update(json.loads(probe("seed")))
            for realm in ("foreign", "owner"):
                issuer = private / realm
                policy = Path(public) / realm
                issuer.mkdir(mode=0o700)
                policy.mkdir(mode=0o700)
                daemon_root = Path(daemon_checkout) if daemon_checkout else public_parent
                env["HASHI_PANEL_POLICY_DIR"] = str(daemon_root / policy.relative_to(public_parent))
                cli = [
                    sys.executable,
                    ROOT / "deploy/caddy/panel_devices.py",
                    "--state",
                    issuer,
                    "--policy",
                    policy,
                    "--hostname",
                    PANEL,
                    "--env-file",
                    "/dev/null",
                    "-f",
                    config,
                ]
                run("prepare", [*cli, "prepare"])
                run("activate", [*cli, "activate", *overlay])
                device = [*cli, "-f", OVERLAY]
                caddy = run("activated Caddy", [*overlay, "ps", "-q", "caddy"]).decode().strip()
                probe("delivery")
                denied(443)
                if realm == "owner":
                    started = run(
                        "activation time",
                        ["docker", "inspect", "-f", "{{.State.StartedAt}}", caddy],
                    )
                run(
                    "issue phone",
                    [*device, "issue", "phone", "--password-stdin"],
                    export_password.encode() + b"\n",
                )
                phone = (issuer / "device-phone/identity.p12").read_bytes()
                probe("delivery")
                if realm == "foreign":
                    foreign = phone
                    run("restore default", [*compose, "up", "-d", "caddy"])
                    wait_ready()
                    caddy = run("default Caddy", [*compose, "ps", "-q", "caddy"]).decode().strip()
                    probe("default")
            run(
                "issue sibling",
                [*device, "issue", "mac", "--password-stdin"],
                export_password.encode() + b"\n",
            )
            sibling = (issuer / "device-mac/identity.p12").read_bytes()
            caddy = run("active Caddy", [*overlay, "ps", "-q", "caddy"]).decode().strip()
            probe("delivery")
            wrong_name = cli.copy()
            wrong_name[wrong_name.index("--hostname") + 1] = "stale.example.test"
            refused = subprocess.run(
                [*wrong_name, "activate", *overlay],
                capture_output=True,
                timeout=180,
                env=env,
                cwd=ROOT,
            )
            if (
                refused.returncode != 1
                or refused.stderr.strip() != b"hostname differs from registry"
            ):
                pytest.fail("invalid activation refusal", pytrace=False)
            probe("active", identity=sibling)
            probe("delivery")
            listener = runpy.run_path(str(ROOT / "tests/infra/test_panel_shared_listener.py"))
            rendered = private / "config.json"
            rendered.write_text(listener["listener"]())
            run(
                "create shared listener",
                [
                    "docker",
                    "create",
                    "--pull=missing",
                    "--user",
                    "0",
                    "--name",
                    xray,
                    "--network",
                    "container:" + caddy,
                    XRAY_IMAGE,
                    "run",
                    "-config",
                    "/tmp/stand.json",
                ],
            )
            xray_created = True
            run("install shared listener", ["docker", "cp", rendered, xray + ":/tmp/stand.json"])
            run("start shared listener", ["docker", "start", xray])
            for port in (443, 10443):
                probe("delivery", port)
                denied(port)
                denied(port, foreign)
                probe("active", port, sibling, 2)
                probe("active", port, phone, 3)
            run("revoke", [*device, "revoke", "phone"])
            for port in (443, 10443):
                denied(port, phone)
                probe("active", port, sibling)
                probe("delivery", port)
            assert (
                run("reload time", ["docker", "inspect", "-f", "{{.State.StartedAt}}", caddy])
                == started
            )
            for service in services:
                cid = run("fixture identity", [*compose, "ps", "-q", service]).decode().strip()
                inspect = json.loads(run("fixture isolation", ["docker", "inspect", cid]))[0]
                assert not inspect["HostConfig"]["PortBindings"]
                for mount in inspect["Mounts"]:
                    if mount["Type"] == "bind":
                        assert service == "caddy" and mount["Destination"] == "/etc/panel-policy"
                        assert not mount["RW"]
            route_logs = run("shared listener logs", ["docker", "logs", xray])
            if any(marker in route_logs for marker in (b"/sub/", b"/panel/", b"accepted")):
                pytest.fail("shared listener recorded a request", pytrace=False)
            for service in ("caddy", "control"):
                logs = run("read fixture logs", [*compose, "logs", "--no-color", service])
                if any(marker in logs for marker in (b"/sub/", b"/panel/", b"/api/")):
                    pytest.fail("request path logged", pytrace=False)
        finally:
            try:
                if xray_created:
                    run("remove shared listener", ["docker", "rm", "-f", xray])
            finally:
                run("remove stand", [*compose, "down", "-v", "--remove-orphans"])
