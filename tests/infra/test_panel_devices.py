"""Issuer host operations using disposable state and a simulated Caddy admin endpoint."""

import importlib
import json
import os
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.mark.parametrize("scenario", ["MT-2 MT-7 MT-8"])
def test_lifecycle(scenario, monkeypatch):
    """MT-2 prepare offline, MT-7 protected exports, MT-8 journaled selective removal."""
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "deploy/caddy"))
    cli = importlib.import_module("panel_devices")
    original = cli.run
    running = {}
    failed = False

    def fake(args, data=b""):
        if args[0] == "openssl":
            return original(args, data)
        if "adapt" in args:
            return b"{}"
        if "wget" in args:
            return json.dumps(running).encode()
        if "cat" in args:
            return (policy / "current.json").read_bytes()
        if "reload" in args:
            running.update(json.loads(data))
            if failed:
                raise subprocess.CalledProcessError(1, "reload")
        return b""

    monkeypatch.setattr(cli, "run", fake)

    def render(host, issuer, leaves, command):
        auth = {
            "ca": {"provider": "inline", "trusted_ca_certs": [cli.certificate(issuer, issuer=True)]}
        }
        server = {
            "listen": [":443"],
            "tls_connection_policies": [{"match": {"sni": [host]}, "client_authentication": auth}],
        }
        policy_json = {"apps": {"http": {"servers": {"public": server}}}}
        return json.dumps(cli.membership(policy_json, host, issuer, leaves)).encode()

    monkeypatch.setattr(cli, "render", render)
    password = os.urandom(24).hex()
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt: password)
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        state, policy = (Path(tmp) / n for n in ("issuer", "policy"))
        for path in (state, policy):
            path.mkdir(mode=0o700)
        a = SimpleNamespace(
            action="prepare",
            state=state,
            policy=policy,
            hostname="panel.example.test",
            env_file="fixture",
            compose_file=[],
            password_stdin=False,
        )
        cli.manage(a)
        assert running == {}
        a.action = "activate"
        a.compose = ["docker", "compose"]
        current = policy / "current.json"
        prepared = current.read_bytes()
        current.write_bytes(b"{}")
        with pytest.raises(ValueError, match="saved policy"):
            cli.manage(a)
        assert running == {}
        current.write_bytes(prepared)
        with monkeypatch.context() as context:

            def stale_render(host, issuer, leaves, command):
                assert command[-7:] == [
                    "run",
                    "--rm",
                    "--no-deps",
                    "-T",
                    "--entrypoint",
                    "caddy",
                    "caddy",
                ]
                return b'{"changed":true}'

            context.setattr(cli, "render", stale_render)
            with pytest.raises(ValueError, match="saved policy"):
                cli.manage(a)
        assert running == {}
        a.action = "status"
        with pytest.raises(ValueError):
            cli.manage(a)
        running.update(json.loads((policy / "current.json").read_bytes()))
        for a.name in ("phone", "mac"):
            a.action = "issue"
            cli.manage(a)
            bundle = state / ("device-" + a.name) / "identity.p12"
            original(
                ["openssl", "pkcs12", "-in", bundle, "-passin", "stdin", "-noout"],
                password.encode() + b"\n",
            )
            with pytest.raises(subprocess.CalledProcessError):
                original(["openssl", "pkcs12", "-in", bundle, "-passin", "stdin", "-noout"], b"\n")
        with pytest.raises(ValueError, match="already used"):
            cli.manage(a)
        # A checkout upgrade may change every other listener. Membership uses the confirmed config.
        monkeypatch.setattr(cli, "render", lambda *args: pytest.fail("unexpected base render"))
        a.action, a.name = "revoke", "phone"
        failed = True
        with pytest.raises(subprocess.CalledProcessError):
            cli.manage(a)
        a.action = "recover"
        failed = False
        cli.manage(a)

        def auth():
            return running["apps"]["http"]["servers"]["public"]["tls_connection_policies"][0][
                "client_authentication"
            ]

        assert auth()["trusted_leaf_certs"] == [cli.certificate(state / "device-mac/cert.pem")]
        a.action, a.name = "revoke", "mac"
        save = cli.save

        def fail_registry(path, data):
            if path.name == "registry.json":
                raise OSError("injected registry failure")
            save(path, data)

        with monkeypatch.context() as context:
            context.setattr(cli, "save", fail_registry)
            with pytest.raises(OSError):
                cli.manage(a)
        assert json.loads(current.read_bytes()) == running
        assert (state / "pending.json").exists()
        a.action = "recover"
        cli.manage(a)
        assert not (state / "pending.json").exists()
        assert auth()["verifiers"] == [{"verifier": "leaf"}]
        assert "trusted_leaf_certs" not in auth()


@pytest.mark.parametrize("scenario", ["MT-7"])
def test_checkpoint_order(scenario, tmp_path, monkeypatch):
    """MT-7 sync both retained files and their directory before publishing credentials."""
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "deploy/caddy"))
    cli = importlib.import_module("panel_devices")
    tmp = tmp_path / "temporary"
    dest = tmp_path / "published"
    tmp.mkdir()
    for name in ("ca.key", "ca.pem"):
        (tmp / name).touch()
    events = []

    def record(path):
        events.append((path, dest.exists()))

    monkeypatch.setattr(cli, "sync_path", record)
    cli.publish_credentials(tmp, dest)
    assert events == [
        (tmp / "ca.key", False),
        (tmp / "ca.pem", False),
        (tmp, False),
        (tmp_path, True),
    ]


@pytest.mark.parametrize(
    "target", ["up-panel", "up-panel-over-ssh"], ids=["MT-2-tunnel", "MT-2-ssh"]
)
def test_make_preflight(target, tmp_path):
    """MT-2 both publication recipes stop on preflight failure before invoking up."""
    makefile = (Path(__file__).resolve().parents[2] / "Makefile").read_text()
    recipe = makefile.split("\n" + target + ": env\n", 1)[1].splitlines()[0]
    definitions = makefile[
        makefile.index("panel_activation =") : makefile.index(
            "endef", makefile.index("panel_activation =")
        )
        + 5
    ]
    compose = "docker compose -f deploy/docker-compose.alert-sender.yml"
    selection = makefile[
        makefile.index("COMPOSE_PANEL_SSH :=") : makefile.index(
            "endif", makefile.index("ifeq ($(PANEL_MTLS),1)")
        )
        + 5
    ]
    (tmp_path / "Makefile").write_text(
        f"COMPOSE := {compose}\nPANEL_MTLS := 1\n{selection}\n{definitions}\nfixture:\n{recipe}\n"
    )
    for name, script in [
        ("docker", "touch docker-invoked; exit 0"),
        ("python3", 'echo "$@" > preflight; exit 1'),
    ]:
        path = tmp_path / name
        path.write_text("#!/bin/sh\n" + script + "\n")
        path.chmod(0o700)
    env = {
        "PATH": str(tmp_path) + ":" + os.defpath,
        "HASHI_PANEL_POLICY_DIR": "policy",
        "HASHI_PANEL_ISSUER_DIR": "issuer",
        "HASHI_PANEL_HOST": "panel.example.test",
    }
    result = subprocess.run(["make", "fixture"], cwd=tmp_path, env=env, capture_output=True)
    assert result.returncode
    invocation = (tmp_path / "preflight").read_text()
    assert "activate docker compose" in invocation
    assert "deploy/docker-compose.panel-mtls.yml" in invocation
    assert not (tmp_path / "docker-invoked").exists()


@pytest.mark.parametrize(
    ("rows", "before", "allowed"),
    [
        (b"", None, True),
        (b"caddy exited", None, True),
        (b"caddy running", "default", True),
        (b"caddy running", "overlay", True),
        (b"caddy running", "other", False),
        (b"caddy restarting", None, False),
        (b"malformed", None, False),
        (None, None, False),
    ],
    ids=[
        "MT-2-down",
        "MT-2-stopped",
        "MT-2-M7",
        "MT-2-overlay",
        "MT-2-drift",
        "MT-2-transient",
        "MT-2-malformed",
        "MT-2-lookup-failed",
    ],
)
def test_activation_state(rows, before, allowed, tmp_path, monkeypatch):
    """MT-2 confirm fresh startup and refuse running drift or indeterminate service state."""
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "deploy/caddy"))
    cli = importlib.import_module("panel_devices")
    policy = tmp_path / "policy"
    state = tmp_path / "state"
    for path in (policy, state):
        path.mkdir()
    (policy / "current.json").write_text('"overlay"')
    (state / "registry.json").write_text('{"hostname":"panel.test","active":[],"policy":"overlay"}')
    calls = []

    def simulate(args, data=b""):
        if "cat" in args:
            return b'"overlay"'
        if "adapt" in args:
            return b'"default"'
        if "ps" in args:
            if rows is None:
                raise subprocess.CalledProcessError(1, "ps")
            return rows
        assert "wget" in args
        calls.append("live")
        assert "up" in calls or before is not None
        return json.dumps("overlay" if "up" in calls else before).encode()

    monkeypatch.setattr(cli, "run", simulate)
    monkeypatch.setattr(cli, "render", lambda *args: b'"overlay"')
    monkeypatch.setattr(cli.subprocess, "run", lambda args, check: calls.append("up"))
    args = SimpleNamespace(
        action="activate",
        hostname="panel.test",
        compose=["docker", "compose"],
        env_file="fixture",
        compose_file=[],
    )
    if allowed:
        cli.operate(args, state, policy)
        assert calls == (["live"] if before else []) + ["up", "live"]
    else:
        with pytest.raises((ValueError, subprocess.CalledProcessError)):
            cli.operate(args, state, policy)
        assert "up" not in calls


@pytest.mark.parametrize("adding", [True, False], ids=["MT-7-pending-issue", "MT-8-pending-revoke"])
def test_cold_journal(adding, tmp_path, monkeypatch):
    """MT-7 MT-8 reject stale checkpoints and boot with the new membership before confirming it."""
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "deploy/caddy"))
    cli = importlib.import_module("panel_devices")
    state, policy = tmp_path / "issuer", tmp_path / "policy"
    state.mkdir()
    policy.mkdir()
    db, journal, current = state / "registry.json", state / "pending.json", policy / "current.json"
    old = ["mac"] if adding else ["mac", "phone"]
    new = ["mac", "phone"] if adding else ["mac"]
    previous = {"active": old, "policy": old, "hostname": "panel.test", "revision": "old"}
    target = dict(previous, active=new, policy=new, revision="new")
    cli.save(db, previous)
    cli.save(current, old)
    cli.save(journal, {"previous": dict(previous, revision="stale"), "target": target})

    def names(leaves):
        return [p.parent.name.removeprefix("device-") for p in leaves]

    monkeypatch.setattr(cli, "membership", lambda policy, host, issuer, leaves: names(leaves))
    monkeypatch.setattr(cli, "render", lambda host, issuer, leaves, cmd: json.dumps(names(leaves)))
    started = []

    def simulate(args, data=b""):
        if "cat" in args:
            return current.read_bytes()
        if "adapt" in args:
            return b"{}"
        if "ps" in args:
            return b"caddy running\ncontrol exited" if started else b""
        assert "wget" in args and started
        return json.dumps(started[-1])

    def start(args, check):
        assert json.loads(current.read_bytes()) == new
        assert args == ["docker", "compose", "up", "-d", "--build"] and check
        if started:
            assert not journal.exists()
            assert json.loads(db.read_bytes()) == target
        else:
            assert journal.exists()
        started.append(new)

    monkeypatch.setattr(cli, "run", simulate)
    monkeypatch.setattr(cli.subprocess, "run", start)
    args = SimpleNamespace(
        action="activate",
        hostname="panel.test",
        compose=["docker", "compose"],
        env_file="fixture",
        compose_file=[],
    )
    with pytest.raises(ValueError, match="journal differs"):
        cli.operate(args, state, policy)
    assert not started
    cli.save(journal, {"previous": previous, "target": target})
    with monkeypatch.context() as context:
        save = cli.save

        def fail_after_registry(path, data):
            save(path, data)
            if path == db:
                raise OSError("checkpoint")

        context.setattr(cli, "save", fail_after_registry)
        with pytest.raises(OSError):
            cli.operate(args, state, policy)
    assert journal.exists()
    cli.operate(args, state, policy)
    assert not journal.exists()
    assert json.loads(db.read_bytes()) == target
    assert started == [new, new]
