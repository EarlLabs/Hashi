"""Measure the shipped Mac runner on the isolated device namespace."""

import base64
import os
import select
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

CLI = ["bash", "/tmp/hashi-vpn.sh"]
OBSERVER = "http://192.88.99.20:18044/"
ROUTES = {
    "shared | vless-reality | via entry": "192.88.99.12",
    "shared | vless-xhttp | via entry": "192.88.99.12",
    "private | vless-reality | direct": "192.88.99.13",
    "private | vless-reality | via entry": "192.88.99.13",
}


def concurrent_connect(document):
    """PN-14 PN-16: both CLI processes pass preflight before either Xray can listen."""
    # Only the executable wrapper and empty barrier flags belong on this layer.
    with tempfile.TemporaryDirectory(dir="/run", prefix="client-race-") as scratch:
        directory = Path(scratch)
        wrapper = directory / "xray"
        wrapper.write_text("""#!/bin/bash
set -eu
cd "$RACE_DIR"
touch "$SIDE.arrived"
while [ ! -f winner.arrived ] || [ ! -f loser.arrived ]; do sleep 0.02; done
if [ "$SIDE" = winner ]; then exec "$REAL_XRAY" "$@"; fi
while [ ! -f listening ]; do sleep 0.02; done
"$REAL_XRAY" "$@" & core=$!
trap 'kill -KILL "$core" 2>/dev/null || :; wait "$core" 2>/dev/null || :; exit 1' TERM
touch attempted
wait "$core" || :
# Outlast the 50-second assertion so the runner must terminate this PID.
exec sleep 90
""")
        wrapper.chmod(0o700)
        clients = []
        try:
            for side, route in (("winner", ["--node", "private", "--direct"]),
                                ("loser", ["--node", "shared", "--transport", "xhttp"])):
                env = dict(os.environ, RACE_DIR=scratch, SIDE=side,
                           REAL_XRAY=os.environ["HASHI_XRAY"], HASHI_XRAY=str(wrapper))
                client = subprocess.Popen(
                    CLI + ["connect", "--port", "51002", *route], env=env,
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL, start_new_session=True,
                )
                clients.append(client)
                client.stdin.write(document)
                client.stdin.close()
                deadline = time.monotonic() + 15
                while not (directory / f"{side}.arrived").exists():
                    if client.poll() is not None or time.monotonic() >= deadline:
                        sys.exit(f"M44_CLIENT_{side.upper()}_ARRIVAL")
                    time.sleep(0.02)
                if client.poll() is not None:
                    sys.exit(f"M44_CLIENT_{side.upper()}_ARRIVAL")
            winner, loser = clients
            if not select.select([winner.stdout], [], [], 12)[0]:
                sys.exit("M44_CLIENT_READY_TIMEOUT")
            if winner.stdout.readline().strip() != b"SOCKS listening on 127.0.0.1:51002":
                sys.exit("M44_CLIENT_READY")
            (directory / "listening").touch()
            try:
                status = loser.wait(timeout=50)
            except subprocess.TimeoutExpired:
                sys.exit("M44_CLIENT_COLLISION_TIMEOUT")
            if status != 1 or loser.stdout.read() or not (directory / "attempted").exists():
                sys.exit("M44_CLIENT_COLLISION")
            probe = subprocess.run(
                ["curl", "-qfs", "--max-time", "8", "--noproxy", "",
                 "--socks5-hostname", "127.0.0.1:51002", OBSERVER],
                capture_output=True, timeout=10,
            )
            if probe.returncode or probe.stdout != b"192.88.99.13":
                sys.exit("M44_EXIT_CHECK")
        finally:
            for client in clients:
                try:
                    os.killpg(client.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    client.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(client.pid, signal.SIGKILL)
                    client.wait(timeout=5)
                client.stdout.close()


def run(action, document):
    """PN-16: compare each selected connection with the observer inside the stand."""
    if action == "client-connect":
        concurrent_connect(document)
        for label, expected in ROUTES.items():
            node, transport, path = label.split(" | ")
            path_args = ["--direct"] if path == "direct" else ["--via", path.split()[1]]
            if transport == "vless-xhttp":
                node, transport, path_args = path.split()[1], "xhttp", []
            args = ["connect", "--port", "51001", "--node", node,
                    "--transport", transport, *path_args]
            with subprocess.Popen(
                CLI + args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, start_new_session=True,
            ) as client:
                try:
                    client.stdin.write(document)
                    client.stdin.close()
                    if not select.select([client.stdout], [], [], 15)[0]:
                        sys.exit("M44_CLIENT_READY_TIMEOUT")
                    if client.stdout.readline().strip() != b"SOCKS listening on 127.0.0.1:51001":
                        sys.exit("M44_CLIENT_READY")
                    with subprocess.Popen(
                        CLI + args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL, start_new_session=True,
                    ) as contender:
                        try:
                            output, _ = contender.communicate(document, timeout=12)
                        except subprocess.TimeoutExpired:
                            os.killpg(contender.pid, signal.SIGKILL)
                            sys.exit("M44_CLIENT_COLLISION_TIMEOUT")
                        if contender.returncode != 1 or output:
                            sys.exit("M44_CLIENT_COLLISION")
                    probe = subprocess.run(
                        ["curl", "-qfs", "--max-time", "8", "--noproxy", "",
                         "--socks5-hostname", "127.0.0.1:51001", OBSERVER],
                        capture_output=True, timeout=10,
                    )
                    if probe.returncode:
                        sys.exit("M44_TRANSFER")
                    if probe.stdout.decode() != expected:
                        sys.exit("M44_EXIT_CHECK")
                finally:
                    if client.poll() is None:
                        os.killpg(client.pid, signal.SIGTERM)
                        try:
                            client.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            os.killpg(client.pid, signal.SIGKILL)
                            sys.exit("M44_CLIENT_CLEANUP")
            print(label, "exit=" + expected)
        return
    listing = action == "client-list"
    args = ["list"] if listing else ["check-all", "--observer", OBSERVER]
    routes = ROUTES.copy()
    if action == "client-outage":
        lines = base64.b64decode(document).decode().splitlines()
        for line in lines:
            uri = urlsplit(line)
            fields = parse_qs(uri.query, keep_blank_values=True)
            if fields["hashi_node"] == ["private"] and fields["hashi_via"] == [""]:
                remaining = "&".join(v for v in uri.query.split("&") if not v.startswith("hashi_"))
                lines.remove(line)
                lines.append(uri._replace(query=remaining).geturl())
                document = base64.b64encode("\n".join(lines).encode())
                legacy = f"{unquote(uri.fragment)} | vless-reality | path unknown"
                routes[legacy] = routes.pop("private | vless-reality | direct")
                break
        else:
            raise ValueError
    result = subprocess.run(CLI + args, input=document, capture_output=True, timeout=60)
    expected = []
    for label, address in routes.items():
        failed = action == "client-outage" and label == "private | vless-reality | via entry"
        status = "connection=failed traffic=failed exit=unavailable" if failed else (
            f"connection=ok traffic=ok exit={address}"
        )
        expected.append(label if listing else f"{label} | {status}")
    if sorted(result.stdout.decode().splitlines()) != sorted(expected):
        raise ValueError
    if action == "client-outage" and result.stdout.decode().splitlines()[-1] != expected[-1]:
        raise ValueError
    if result.returncode != int(action == "client-outage"):
        raise ValueError
    print(result.stdout.decode(), end="")


if __name__ == "__main__":
    try:
        run(sys.argv[1], sys.stdin.buffer.read())
    except Exception:
        sys.exit("M44_CLIENT_CHECK")
