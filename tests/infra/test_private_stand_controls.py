"""Private walk boundaries that can run without an engine."""

import asyncio
import importlib.util
import os
import shutil
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("project", ["hashi", "hashi-m43-" + "0" * 32])
def test_pn_12_private_controls_require_the_lease_and_the_private_control_label(tmp_path, project):
    """PN-12: an unrelated control container cannot receive private walk operations."""
    scripts = tmp_path / "scripts/acceptance"
    scripts.mkdir(parents=True)
    walk = scripts / "private-nodes.sh"
    shutil.copy(ROOT / "scripts/acceptance/private-nodes.sh", walk)
    lease = scripts / "health-watch.sh"
    lease.write_text('#!/bin/sh\necho "$PROJECT"\n')
    lease.chmod(0o755)
    docker = tmp_path / "docker"
    docker.write_text('#!/bin/sh\necho "$*" >> calls\n')
    docker.chmod(0o755)
    run = subprocess.run(
        [walk, "nodes"],
        capture_output=True,
        env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", PROJECT=project),
    )
    assert run.returncode != 0
    calls = tmp_path / "calls"
    if project == "hashi":
        assert not calls.exists()
    else:
        (only,) = calls.read_text().splitlines()
        assert only.startswith("ps ") and "io.hashi.acceptance.private-nodes=true" in only


def test_pn_7_pn_8_pn_12_private_measurement_is_confined_to_an_internal_network():
    """PN-7 PN-8 PN-12: every possible exit can reach only the isolated measurement network."""
    model = yaml.safe_load((ROOT / "deploy/docker-compose.private-stand.yml").read_text())
    assert model["networks"]["measurement"]["internal"] is True
    services = model["services"]
    for service in services.values():
        assert set(service["networks"]) == {"measurement"}
        assert "ports" not in service and "network_mode" not in service
        assert service["logging"] == {"driver": "none"}
    exits = [
        services[node]["networks"]["measurement"]["ipv4_address"]
        for node in ("entry", "shared", "private")
    ]
    assert len(set(exits)) == 3


def test_pn_12_synthetic_ssh_refuses_unrecognized_commands(tmp_path):
    """PN-12: unrecognized commands receive a refusal without a command transcript."""
    spec = importlib.util.spec_from_file_location("private_ssh", ROOT / ".e2e/private_ssh.py")
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    process = Mock(command="unrecognized fixture operation")
    asyncio.run(fixture.command(process, tmp_path))
    process.exit.assert_called_once_with(1)
    process.stdout.write.assert_called_once_with("")
    assert not list(tmp_path.iterdir())


@pytest.mark.asyncio
async def test_pn_6_pn_11_apply_shim_accepts_sftp_inside_its_node_root(tmp_path):
    """PN-6 PN-11: the apply transport places the node's config through an SSH session."""
    import socket

    import asyncssh

    spec = importlib.util.spec_from_file_location("private_ssh", ROOT / ".e2e/private_ssh.py")
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    remote = tmp_path / "host"
    folder = remote / "opt/hashi/conf"
    folder.mkdir(parents=True)
    identity = asyncssh.generate_private_key("ssh-ed25519")
    host = asyncssh.generate_private_key("ssh-ed25519")
    near, far = socket.socketpair()
    async with asyncio.timeout(5):
        client, server = await asyncio.gather(
            asyncssh.run_client(
                near,
                host="stand.invalid",
                config=None,
                username="root",
                client_keys=[identity],
                known_hosts=([host.convert_to_public()], [], []),
                agent_path=None,
            ),
            asyncssh.run_server(
                far,
                config=None,
                server_host_keys=[host],
                server_factory=lambda: fixture.Host(identity.convert_to_public()),
                sftp_factory=lambda chan: asyncssh.SFTPServer(chan, chroot=os.fsencode(remote)),
                process_factory=lambda proc: fixture.command(proc, tmp_path),
            ),
        )
        try:
            async with client.start_sftp_client() as sftp:
                async with sftp.open("/opt/hashi/conf/fixture.pending", "w") as stream:
                    await stream.write("{}")
                await sftp.posix_rename(
                    "/opt/hashi/conf/fixture.pending", "/opt/hashi/conf/node.json"
                )
            assert (folder / "node.json").read_text() == "{}"
            rejected = await client.run("unsupported", check=False)
            assert rejected.exit_status == 1
        finally:
            client.close()
            server.close()
            await asyncio.gather(client.wait_closed(), server.wait_closed())


@pytest.mark.asyncio
async def test_pn_3_pn_11_denial_changes_only_the_identity_and_stale_reuses_the_saved_link(
    tmp_path, monkeypatch
):
    """PN-3 PN-11: test the private listener with its own transport parameters each time."""
    import io
    from urllib.parse import urlsplit

    spec = importlib.util.spec_from_file_location(
        "private_control", ROOT / ".e2e/private_node_control.py"
    )
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    fixture.STATE = tmp_path
    (tmp_path / "listener-port").write_text("9443")
    route = urlsplit("vless://fixture-one@192.88.99.11:9443?type=tcp&sid=fixture")
    ordinary = urlsplit("vless://fixture-two@192.88.99.11:8443?type=tcp")
    returned = {"assigned": [route], "ordinary": [ordinary]}

    async def current(api, nickname):
        return returned[nickname]

    sink = io.StringIO()
    monkeypatch.setattr(fixture, "route_uris", current)
    monkeypatch.setattr(fixture.sys, "stdout", sink)
    await fixture.select_route(None, "denied", "ordinary", "dedicated")
    attempted = urlsplit(sink.getvalue())
    same_listener = (attempted.hostname, attempted.port, attempted.query) == (
        route.hostname,
        route.port,
        route.query,
    )
    borrowed = attempted.username == ordinary.username
    assert same_listener and borrowed

    returned["ordinary"] = [attempted]
    sink.seek(0)
    sink.truncate()
    await fixture.select_route(None, "remember", "ordinary", "dedicated")
    assert not sink.getvalue()
    returned["ordinary"] = [ordinary]
    await fixture.select_route(None, "missing", "ordinary", "dedicated")
    await fixture.select_route(None, "stale", "ordinary", "dedicated")
    remembered = sink.getvalue() == attempted.geturl()
    assert remembered


def test_pn_7_pn_12_measurement_scripts_parse_on_the_node_image_python():
    """PN-7 PN-12: the observer and clients must start on pre-3.14 image interpreters."""
    import ast

    for filename in ("private_exit_observer.py", "private_node_runtime.py", "private_client.py"):
        ast.parse((ROOT / ".e2e" / filename).read_text(), feature_version=(3, 10))


def test_pn_12_measurement_failure_reports_only_an_allowlisted_line():
    """PN-12: diagnostics can identify a phase without forwarding subprocess output."""
    import runpy

    reporter = runpy.run_path(str(ROOT / "tests/e2e/control/test_private_subscription_refresh.py"))
    category = reporter["failure_category"]
    assert category(b"arbitrary details\nM44_TRANSFER\n") == "M44_TRANSFER"
    for phase in ("M44_CLIENT_WINNER_ARRIVAL", "M44_CLIENT_LOSER_ARRIVAL"):
        assert category(phase.encode()) == phase
    assert category(b"M44_CLIENT_READY\n") == "M44_CLIENT_READY"
    assert category(b"M44_CLIENT_COLLISION_TIMEOUT\n") == "M44_CLIENT_COLLISION_TIMEOUT"
    assert category(b"M44_CLIENT_CHECK private details") == "M44_STAND_ACTION"
    assert category(b"M44_TRANSFER arbitrary details") == "M44_STAND_ACTION"


def test_pn_12_stopped_control_allows_only_leased_plane_teardown(tmp_path):
    """PN-12: stopped control retains its private label and lease for cleanup."""
    scripts = tmp_path / "scripts/acceptance"
    scripts.mkdir(parents=True)
    walk = scripts / "private-nodes.sh"
    shutil.copy(ROOT / "scripts/acceptance/private-nodes.sh", walk)
    project = "hashi-m43-" + "0" * 32
    lease = scripts / "health-watch.sh"
    lease.write_text(f"#!/bin/sh\necho {project}\n")
    lease.chmod(0o755)
    docker = tmp_path / "docker"
    docker.write_text(
        '#!/bin/sh\ncase "$1 $2" in "ps -aq") echo 0123456789ab ;; '
        '"compose --env-file") echo "$*" > removed ;; *) exit 1 ;; esac\n'
    )
    docker.chmod(0o755)
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}")
    assert subprocess.run([walk, "apply"], env=env, capture_output=True).returncode
    subprocess.run([walk, "down"], env=env, capture_output=True, check=True)
    command = (tmp_path / "removed").read_text()
    assert f"-p {project}-private " in command and command.endswith("down -v\n")


def test_pn_12_private_boot_refuses_inherited_binds_and_extra_services():
    """PN-12: inspect merged mounts without opening any mount source."""
    import runpy

    isolated = runpy.run_path(str(ROOT / ".e2e/private_mounts.py"))["isolated"]
    volumes = [{"type": "volume", "source": "fixture"}]
    model = {"services": {"control": {"volumes": volumes}}}
    assert isolated(model, ["control"])
    volumes.append({"type": "bind", "source": "/synthetic/unopened"})
    assert not isolated(model, ["control"])
    assert not isolated({"services": {"control": {}, "unrelated": {}}}, ["control"])


def test_pn_3_pn_10_refresh_precedes_apply_at_both_transitions(monkeypatch):
    """PN-3 PN-10: both ownership changes take effect in delivery before host apply."""
    import runpy

    module = runpy.run_path(str(ROOT / "tests/e2e/control/test_private_subscription_refresh.py"))
    phase = module["pn_3_pn_10_publication_and_immediate_withdrawal"]
    actions = []
    monkeypatch.setitem(phase.__globals__, "step", lambda *args: actions.append(args))
    phase()
    assert actions == [
        ("assign", "everyone"),
        ("check-public-refresh",),
        ("apply",),
        ("check-public",),
        ("assign", "assigned"),
        ("check-refresh",),
        ("apply",),
        ("check-restricted",),
        ("check-later",),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("nickname", ["assigned", "ordinary", "later"])
async def test_pn_3_pn_10_pn_11_existing_link_refresh(monkeypatch, nickname):
    """PN-3 PN-10 PN-11: publication and restriction refresh the anonymously held original link."""
    import httpx

    spec = importlib.util.spec_from_file_location(
        "private_control", ROOT / ".e2e/private_node_control.py"
    )
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    client = httpx.AsyncClient
    from unittest.mock import MagicMock, mock_open

    receipt = MagicMock()
    receipt.exists.side_effect = [False, True, True]
    receipt.open = mock_open()
    receipt.read_text.side_effect = lambda: receipt.open().write.call_args.args[0]
    state = MagicMock()
    state.__truediv__.return_value = receipt
    fixture.STATE = state
    calls = []
    phase = "initial"

    def serve(request):
        calls.append(("cookie" in request.headers, "authorization" in request.headers))
        if request.url.path == "/api/users":
            return httpx.Response(200, json=[{"id": "1", "nickname": nickname}])
        if request.url.path == "/api/users/1/subscription":
            return httpx.Response(200, json={"url": f"/sub/{phase}"})
        if request.url.path != "/sub/initial":
            return httpx.Response(404)
        return httpx.Response(200, content=phase.encode())

    transport = httpx.MockTransport(serve)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=transport, **kw))
    async with client(
        base_url="http://fixture.invalid", transport=transport, cookies={"operator": "fixture"}
    ) as api:
        for phase in ("initial", "public", "restricted"):
            assert await fixture.subscription_document(api, nickname) == phase.encode()
    assert calls == [(True, False)] * 2 + [(False, False)] * 3


def test_pn_3_pn_11_each_saved_configuration_is_tested_before_and_after_apply(tmp_path):
    """PN-3 PN-11: exercise the same six saved clients with both expected outcomes."""
    scripts = tmp_path / "scripts/acceptance"
    scripts.mkdir(parents=True)
    walk = scripts / "private-nodes.sh"
    shutil.copy(ROOT / "scripts/acceptance/private-nodes.sh", walk)
    lease = scripts / "health-watch.sh"
    lease.write_text("#!/bin/sh\necho hashi-m43-" + "0" * 32 + "\n")
    lease.chmod(0o755)
    docker = tmp_path / "docker"
    docker.write_text("""#!/bin/sh
case "$1" in
  ps) echo 0123456789ab ;;
  exec) read -r selection; echo "$selection" ;;
  compose) for outcome do :; done; read -r selection; echo "$selection $outcome" >> checks ;;
esac
""")
    docker.chmod(0o755)
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}")
    for action, expected in (("check-public", "private"), ("check-restricted", "closed")):
        subprocess.run([walk, action], env=env, capture_output=True, check=True)
        checks = (tmp_path / "checks").read_text().splitlines()
        assert sorted(line for line in checks if line.startswith("stale ")) == sorted(
            f"stale {actor} {route} {expected}"
            for actor in ("ordinary", "later", "later-link")
            for route in ("direct", "dedicated")
        )
        (tmp_path / "checks").unlink()


@pytest.mark.parametrize("_rule", [None], ids=["PN-16"])
def test_device_build_uses_only_the_recipe_before_startup(_rule):
    """PN-16: both walks build the client tools before starting the isolated namespaces."""
    walk = (ROOT / "scripts/acceptance/private-nodes.sh").read_text()
    build = "docker build -t hashi-e2e-m44-device - < .e2e/private-device.Dockerfile"
    assert walk.index(build) < walk.index('"${compose[@]}" up -d --pull never')
    recipe = (ROOT / ".e2e/private-device.Dockerfile").read_text().splitlines()
    assert recipe[0] == "FROM hashi-e2e-m43-prober"
    assert recipe[1].startswith("RUN apk add --no-cache ")


@pytest.mark.parametrize("failed", ["pytest", "private-down", "control-down"])
def test_failed_tcp_replay_releases_both_stacks(tmp_path, failed):
    """HT-10: a failing replay or teardown still attempts cleanup of both leased stacks."""
    scripts = tmp_path / "scripts/acceptance"
    scripts.mkdir(parents=True)
    runner = scripts / "tcp-hops.sh"
    shutil.copy(ROOT / "scripts/acceptance/tcp-hops.sh", runner)
    python = tmp_path / ".venv/bin/python"
    python.parent.mkdir(parents=True)
    for path, action in (
        (python, "pytest"),
        (scripts / "health-watch.sh", 'control-$1'),
        (scripts / "private-nodes.sh", 'private-$1'),
    ):
        path.write_text(f'#!/bin/sh\naction="{action}"\necho "$action" >> calls\n'
                        'test "$action" != "$FAILED"\n')
        path.chmod(0o755)
    result = subprocess.run(["bash", runner], env=dict(os.environ, FAILED=failed))
    assert result.returncode != 0
    assert (tmp_path / "calls").read_text().splitlines() == [
        "control-up", "pytest", "private-down", "control-down",
    ]
