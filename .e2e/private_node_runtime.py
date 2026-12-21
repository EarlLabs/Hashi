"""Install SFTP-delivered configs and read process state inside one disposable namespace."""

import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path("/run/private-stand")


def quiet(*argv, capture=False):
    return subprocess.run(
        argv,
        check=True,
        stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
    ).stdout


def install(source, loaded):
    manifest = (source.parent / "docker-compose.yml").read_text()
    services = re.split(r"^  ([a-z0-9-]+):$", manifest, flags=re.MULTILINE)
    declared = dict(zip(services[1::2], services[2::2], strict=True))
    paths = sorted(source.glob("*"))
    if not declared or {p.stem for p in paths} != set(declared):
        raise ValueError
    for path in paths:
        name = path.stem
        if not re.fullmatch(r"[a-z0-9-]{1,48}", name) or path.suffix not in {".json", ".conf"}:
            raise ValueError
        body = path.read_bytes()
        digest = hashlib.sha256(body).hexdigest()
        if f'io.hashi.config-digest: "{digest}"' not in declared[name]:
            raise ValueError
        previous = loaded.get(name)
        if previous and previous[0] == digest and alive(name, previous[1]):
            continue
        config = ROOT / path.name
        if path.suffix == ".conf":
            if config.exists() and (Path("/sys/class/net") / name).exists():
                quiet("awg-quick", "down", str(config))
            config.write_bytes(body)
            quiet("awg-quick", "up", str(config))
            pid = None
        else:
            if previous and alive(name, previous[1]):
                os.kill(previous[1], signal.SIGTERM)
                os.waitpid(previous[1], 0)
            config.write_bytes(body)
            proc = subprocess.Popen(
                ["xray", "run", "-config", str(config)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            pid = proc.pid
        loaded[name] = (digest, pid, time.monotonic_ns())


def alive(name, pid):
    if pid is None:
        return (Path("/sys/class/net") / name).exists()
    try:
        return Path(f"/proc/{pid}/comm").read_text().strip() == "xray" and (
            Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"
        )
    except FileNotFoundError:
        return False


def ports():
    lines = []
    for protocol in ("tcp", "udp"):
        for family in ("", "6"):
            path = Path("/proc/net") / (protocol + family)
            if path.exists():
                for line in path.read_text().splitlines()[1:]:
                    fields = line.split()
                    if fields[3] == ("0A" if protocol == "tcp" else "07"):
                        port = int(fields[1].split(":")[1], 16)
                        lines.append(f"{protocol} LISTEN 0 0 *:{port} *:*")
    return "\n".join(lines)


def serve(role):
    if role not in {"entry", "shared", "private"}:
        raise ValueError
    jobs = Path("/run/m44-jobs") / role
    loaded = {}
    while True:
        for job in sorted(jobs.glob("*.job")):
            output, status = "", 0
            try:
                verb, name = json.loads(job.read_text())
                if verb == "apply":
                    install(jobs / "root/opt/hashi/conf", loaded)
                elif verb == "inspect":
                    output = "\n".join(
                        f"{key}|{digest}|true|false|{start}"
                        for key, (digest, pid, start) in loaded.items()
                        if alive(key, pid)
                    )
                elif verb == "tcp-probe" and role == "private":
                    from urllib.parse import urlsplit

                    uri = urlsplit(name)
                    if uri.scheme != "vless" or uri.hostname != "192.88.99.11":
                        raise ValueError
                    sys.path.insert(0, "/opt/prober")
                    from prober import through_xray

                    fetched, address = through_xray(name, "http://192.88.99.20:18044/", timeout=4)
                    output = json.dumps([fetched, address])
                elif verb == "ports":
                    output = ports()
                elif (verb in {"peers", "latest-handshakes", "transfer"}
                      and name in loaded and loaded[name][1] is None):
                    output = quiet("awg", "show", name, verb, capture=True)
                else:
                    status = 1
            except Exception:
                status = 1
            pending = job.with_suffix(".writing")
            pending.write_text(json.dumps([status, output]))
            os.chown(pending, jobs.stat().st_uid, -1)
            pending.rename(job.with_suffix(".reply"))
            job.unlink()
        time.sleep(0.05)


if __name__ == "__main__":
    os.umask(0o077)
    serve(sys.argv[1])
