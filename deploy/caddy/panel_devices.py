"""Manage panel identities on the issuer host. See deploy/caddy/panel-policy.md."""

import argparse
import copy
import fcntl
import getpass
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
import warnings
from pathlib import Path

from panel_policy import certificate, render, trusted_parent


def require(condition, message):
    if not condition:
        raise ValueError(message)


def run(args, data=b""):
    return subprocess.run(args, input=data, capture_output=True, check=True).stdout


def save(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".writing-", delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(json.dumps(data).encode())
            out.flush()
            os.fsync(out.fileno())
            os.replace(tmp, path)
            fd = os.open(path.parent, os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            tmp.unlink(missing_ok=True)


def sync_path(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def publish_credentials(tmp, dest):
    for path in sorted(tmp.iterdir()):
        sync_path(path)
    sync_path(tmp)
    tmp.rename(dest)
    sync_path(dest.parent)


def membership(policy, host, issuer, leaves):
    updated = copy.deepcopy(policy)
    servers = updated["apps"]["http"]["servers"].values()
    (public,) = [server for server in servers if ":443" in server["listen"]]
    (auth,) = [
        p["client_authentication"]
        for p in public["tls_connection_policies"]
        if p.get("match", {}).get("sni") == [host]
    ]
    require(
        auth["ca"]
        == {"provider": "inline", "trusted_ca_certs": [certificate(issuer, issuer=True)]},
        "issuer differs from confirmed policy",
    )
    auth.pop("trusted_leaf_certs", None)
    auth.pop("verifiers", None)
    if leaves:
        auth["trusted_leaf_certs"] = [certificate(p) for p in leaves]
    else:
        auth["verifiers"] = [{"verifier": "leaf"}]
    return updated


def issue(state, name, stdin):
    require(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", name), "invalid device name")
    dest = state / ("device-" + name)
    require(not dest.exists(), "device name already used")
    if stdin:
        require(not sys.stdin.isatty(), "use a private pipe for --password-stdin")
        password = sys.stdin.buffer.readline(1026).removesuffix(b"\n")
    else:
        warnings.simplefilter("error", getpass.GetPassWarning)
        password = getpass.getpass("Export password: ").encode()
        require(password == getpass.getpass("Confirm password: ").encode(), "password mismatch")
    require(
        0 < len(password) <= 1023 and not any(c in password for c in (0, 10, 13)),
        "invalid export password",
    )
    with tempfile.TemporaryDirectory(dir=state) as d:
        tmp = Path(d)
        key, csr, cert = (tmp / n for n in ("leaf.key", "leaf.csr", "cert.pem"))
        run(
            [
                "openssl",
                "req",
                "-new",
                "-nodes",
                "-newkey",
                "rsa:2048",
                "-keyout",
                key,
                "-out",
                csr,
                "-subj",
                "/CN=" + name,
            ]
        )
        ext = tmp / "extensions"
        ext.write_text(
            "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=clientAuth\n"
        )
        run(
            [
                "openssl",
                "x509",
                "-req",
                "-in",
                csr,
                "-CA",
                state / "issuer/ca.pem",
                "-CAkey",
                state / "issuer/ca.key",
                "-set_serial",
                "0x01" + os.urandom(18).hex(),
                "-days",
                "365",
                "-sha256",
                "-extfile",
                ext,
                "-out",
                cert,
            ]
        )
        run(
            [
                "openssl",
                "pkcs12",
                "-export",
                "-inkey",
                key,
                "-in",
                cert,
                "-name",
                name,
                "-keypbe",
                "PBE-SHA1-3DES",
                "-certpbe",
                "PBE-SHA1-3DES",
                "-macalg",
                "sha1",
                "-out",
                tmp / "identity.p12",
                "-passout",
                "stdin",
            ],
            password + b"\n",
        )
        for file in (csr, key, ext):
            file.unlink()
        publish_credentials(tmp, dest)


def manage(a):
    mask = os.umask(0o077)
    try:
        locked_manage(a)
    finally:
        os.umask(mask)


def locked_manage(a):
    state, policy = a.state.resolve(), a.policy.resolve()
    repo = Path(__file__).resolve().parents[2]
    for path in (a.state, a.policy):
        with trusted_parent(path / "entry") as fd:
            info = os.fstat(fd)
            require(
                info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o700,
                "use dedicated owner-only directories (0700)",
            )
    require(
        state != policy
        and state not in policy.parents
        and policy not in state.parents
        and repo not in state.parents
        and repo != state,
        "unsafe issuer location",
    )
    with trusted_parent(state / "lock") as fd, trusted_parent(policy / "lock") as public_fd:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(public_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for entry in state.rglob("*"):
            info = entry.lstat()
            private_file = stat.S_ISREG(info.st_mode) and info.st_nlink == 1
            require(
                (private_file or stat.S_ISDIR(info.st_mode))
                and info.st_uid == os.geteuid()
                and not info.st_mode & 0o077,
                "unsafe issuer contents",
            )
        operate(a, state, policy)


def operate(a, state, policy):
    current = policy / "current.json"
    db = state / "registry.json"
    pending = state / "pending.json"
    for entry in policy.iterdir():
        info = entry.lstat()
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_uid == os.geteuid()
            and info.st_nlink == 1
            and not info.st_mode & 0o022,
            "unsafe public policy file",
        )
        if (
            a.action in ("recover", "activate")
            and pending.exists()
            and entry.name.startswith(".writing-")
        ):
            entry.unlink()
        else:
            require(entry == current, "policy directory contains unexpected files")
    prefix = ["docker", "compose", "--env-file", a.env_file]
    for file in a.compose_file or ["deploy/docker-compose.yml", "deploy/docker-compose.public.yml"]:
        prefix += ["-f", file]
    prefix += ["exec", "-T", "caddy"]
    caddy = prefix + ["caddy"]

    def live():
        return json.loads(run(prefix + ["wget", "-qO-", "http://127.0.0.1:2019/config/"]))

    def leaf_paths(active):
        require(
            len(set(active)) == len(active)
            and all(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", n) for n in active),
            "invalid registry membership",
        )
        return [state / ("device-" + n) / "cert.pem" for n in sorted(active)]

    def candidate(active):
        leaves = leaf_paths(active)
        return json.loads(render(a.hostname, state / "issuer/ca.pem", leaves, caddy))

    if a.action == "prepare":
        require(
            not pending.exists() and not db.exists() and not current.exists(),
            "already prepared or interrupted; inspect issuer and policy directories",
        )
        require(not any(state.iterdir()), "prepare requires an empty issuer directory")
        base = Path(__file__).with_name("Caddyfile").read_bytes()
        expected = json.loads(
            run(caddy + ["adapt", "--config", "/dev/stdin", "--adapter", "caddyfile"], base)
        )
        require(live() == expected, "running policy differs from M7")
        with tempfile.TemporaryDirectory(dir=state) as d:
            tmp = Path(d)
            run(
                [
                    "openssl",
                    "req",
                    "-x509",
                    "-newkey",
                    "rsa:3072",
                    "-nodes",
                    "-sha256",
                    "-days",
                    "3650",
                    "-subj",
                    "/CN=Panel Device CA",
                    "-addext",
                    "basicConstraints=critical,CA:TRUE,pathlen:0",
                    "-addext",
                    "keyUsage=critical,keyCertSign,cRLSign",
                    "-keyout",
                    tmp / "ca.key",
                    "-out",
                    tmp / "ca.pem",
                ]
            )
            publish_credentials(tmp, state / "issuer")
        blank = candidate([])
        save(current, blank)
        save(db, {"hostname": a.hostname, "active": [], "policy": blank})
        print("Prepared empty policy. Start the overlay, then run status.")
        return

    registry = json.loads(db.read_bytes())
    require(a.hostname == registry["hostname"], "hostname differs from registry")
    if a.action == "list":
        for path in sorted(state.glob("device-*")):
            name = path.name[7:]
            require(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", name), "invalid stored name")
            print(
                name,
                "enabled in registry" if name in registry["active"] else "inactive in registry",
            )
        require(not pending.exists(), "update pending; run recover")
        return
    saved = json.loads(current.read_bytes())

    def read_journal():
        journal = json.loads(pending.read_bytes())
        require(
            isinstance(journal, dict) and set(journal) == {"previous", "target"},
            "journal lacks a verifiable registry checkpoint",
        )
        previous, target = journal["previous"], journal["target"]
        require(
            registry in (previous, target)
            and previous["hostname"] == target["hostname"] == a.hostname
            and len(set(previous["active"]) ^ set(target["active"])) == 1,
            "journal differs from registry",
        )
        for record in (previous, target):
            require(
                record["policy"]
                == membership(
                    previous["policy"],
                    a.hostname,
                    state / "issuer/ca.pem",
                    leaf_paths(record["active"]),
                ),
                "journal differs from expected device policy",
            )
        return target

    def finish(target):
        save(db, target)
        pending.unlink()
        sync_path(state)

    if a.action == "activate":
        recovering = pending.exists()
        target = read_journal() if recovering else registry
        desired = target["policy"]
        prefix = a.compose
        require(prefix[:2] == ["docker", "compose"], "expected Compose command")
        oneshot = prefix + ["run", "--rm", "--no-deps", "-T", "--entrypoint"]
        caddy = oneshot + ["caddy", "caddy"]
        require(
            saved in (registry["policy"], desired)
            and registry["policy"] == candidate(registry["active"]),
            "saved policy differs from target configuration or registry",
        )
        if recovering:
            require(
                desired == candidate(target["active"]), "journal differs from target deployment"
            )
        mounted = json.loads(run(oneshot + ["cat", "caddy", "/etc/panel-policy/current.json"]))
        require(saved == mounted, "target policy mount differs")
        base = Path(__file__).with_name("Caddyfile").read_bytes()
        default = json.loads(
            run(caddy + ["adapt", "--config", "/dev/stdin", "--adapter", "caddyfile"], base)
        )
        # Query the project without a positional service: a down project has no containers.
        rows = run(prefix + ["ps", "--all", "--format", "{{.Service}} {{.State}}"]).splitlines()
        states = []
        for row in rows:
            fields = row.split()
            require(len(fields) == 2, "unknown Compose service state")
            if fields[0] == b"caddy":
                states.append(fields[1])
        require(states in ([], [b"exited"], [b"created"], [b"running"]), "unknown Caddy state")
        prefix = prefix + ["exec", "-T", "caddy"]
        if states == [b"running"]:
            if recovering:
                require(live() == saved == desired, "update pending on running Caddy; run recover")
            else:
                require(live() in (default, saved), "unexpected running configuration")
        if recovering:
            save(current, desired)
            require(
                json.loads(run(oneshot + ["cat", "caddy", "/etc/panel-policy/current.json"]))
                == desired,
                "recovery startup mount unconfirmed",
            )
        warm_recovery = recovering and states == [b"running"]
        if warm_recovery:
            require(
                json.loads(run(prefix + ["cat", "/etc/panel-policy/current.json"])) == desired
                and live() == desired,
                "warm recovery unconfirmed",
            )
            finish(target)
        subprocess.run(a.compose + ["up", "-d", "--build"], check=True)
        for _ in range(30):
            try:
                require(live() == desired, "activation unconfirmed")
                break
            except subprocess.CalledProcessError:
                time.sleep(1)
        else:
            raise ValueError("activation unconfirmed")
        if recovering:
            require(
                json.loads(current.read_bytes())
                == desired
                == json.loads(run(prefix + ["cat", "/etc/panel-policy/current.json"])),
                "recovery persistence unconfirmed",
            )
            if not warm_recovery:
                finish(target)
            print("Running and saved policy confirmed.")
        return
    try:
        mounted = json.loads(run(prefix + ["cat", "/etc/panel-policy/current.json"]))
    except subprocess.CalledProcessError:
        if pending.exists() and a.action == "recover":
            raise ValueError(
                "If Caddy is down, recover with the panel Make target and PANEL_MTLS=1."
            ) from None
        raise
    require(mounted == saved, "overlay mount differs from saved policy")
    running = live()
    require(
        registry["policy"]
        == membership(
            registry["policy"], a.hostname, state / "issuer/ca.pem", leaf_paths(registry["active"])
        ),
        "registry differs from confirmed membership",
    )
    if pending.exists():
        require(a.action == "recover", "update pending; run recover")
        target = read_journal()
    else:
        require(
            saved == running == registry["policy"], "running and saved policy must match registry"
        )
        if a.action in ("recover", "status"):
            print("Running and saved policy confirmed.")
            return
        active = set(registry["active"])
        if a.action == "issue":
            issue(state, a.name, a.password_stdin)
            active.add(a.name)
        else:
            require(a.name in active, "device is not active")
            active.remove(a.name)
        target = {
            "hostname": a.hostname,
            "active": sorted(active),
            "policy": membership(saved, a.hostname, state / "issuer/ca.pem", leaf_paths(active)),
        }
        target["revision"] = os.urandom(16).hex()
        save(pending, {"previous": registry, "target": target})
    desired = target["policy"]
    require(
        target["hostname"] == a.hostname
        and desired
        == membership(
            registry["policy"], a.hostname, state / "issuer/ca.pem", leaf_paths(target["active"])
        ),
        "journal differs from expected device policy",
    )
    require(
        all(cfg in (registry["policy"], desired) for cfg in (saved, running)),
        "unexpected policy drift",
    )
    data = json.dumps(desired).encode()
    run(caddy + ["validate", "--config", "/dev/stdin"], data)
    if running != desired:
        run(caddy + ["reload", "--config", "/dev/stdin", "--address", "127.0.0.1:2019"], data)
    require(live() == desired, "reload unconfirmed; run recover")
    save(current, desired)
    require(
        json.loads(run(prefix + ["cat", "/etc/panel-policy/current.json"])) == desired
        and live() == desired,
        "persistence unconfirmed; run recover",
    )
    finish(target)
    print("Running and saved policy confirmed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--policy", required=True, type=Path)
    parser.add_argument("--hostname", required=True)
    parser.add_argument("--env-file", default=".env")
    parser.add_argument("-f", "--compose-file", action="append")
    subs = parser.add_subparsers(dest="action", required=True)
    for action in ("prepare", "status", "list", "recover", "issue", "revoke"):
        sub = subs.add_parser(action)
        if action in ("issue", "revoke"):
            sub.add_argument("name")
        if action == "issue":
            sub.add_argument("--password-stdin", action="store_true")
    activate = subs.add_parser("activate", help="locked activation used by the panel Make targets")
    activate.add_argument("compose", nargs=argparse.REMAINDER)
    try:
        manage(parser.parse_args())
    except (
        OSError,
        ValueError,
        subprocess.SubprocessError,
        getpass.GetPassWarning,
        EOFError,
        KeyError,
        TypeError,
    ) as exc:
        print(
            str(exc)
            if type(exc) is ValueError
            else "Operation unconfirmed. Check prerequisites and recovery instructions.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
