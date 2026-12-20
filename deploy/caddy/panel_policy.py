"""Render an opt-in JSON configuration using the target Caddy's environment."""

import argparse
import base64
import json
import os
import re
import secrets
import stat
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def trusted_parent(path):
    path = path.absolute()
    if ".." in path.parts or not path.name:
        raise ValueError("unsafe policy path")
    # Darwin exposes these system directories through root-owned aliases.
    if sys.platform == "darwin" and path.parts[1:2] in (("var",), ("tmp",)):
        path = Path("/private", *path.parts[1:])
    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
    directory = os.open("/", flags)
    try:
        for index, name in enumerate(path.parts[1:-1], start=1):
            child = os.open(name, flags, dir_fd=directory)
            os.close(directory)
            directory = child
            info = os.fstat(directory)
            system_tmp = (
                Path(*path.parts[: index + 1]) in (Path("/tmp"), Path("/private/tmp"))
                and index < len(path.parts) - 2
                and info.st_uid == 0
                and info.st_mode & stat.S_ISVTX
            )
            if info.st_uid not in (0, os.geteuid()) or (info.st_mode & 0o022 and not system_tmp):
                raise ValueError("unsafe policy directory")
        yield directory
    finally:
        os.close(directory)


def write_candidate(path, data):
    with trusted_parent(path) as directory:
        temporary = ".candidate-" + secrets.token_hex(16)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        fd = os.open(temporary, flags, 0o644, dir_fd=directory)
        try:
            with os.fdopen(fd, "wb") as target:
                target.write(data)
            os.link(temporary, path.name, src_dir_fd=directory, dst_dir_fd=directory)
        finally:
            os.unlink(temporary, dir_fd=directory)


def certificate(path, *, issuer=False):
    with trusted_parent(path) as directory:
        try:
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        except OSError as exc:
            raise ValueError("unsafe public certificate input") from exc
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid not in (0, os.geteuid())
                or info.st_mode & 0o022
            ):
                raise ValueError("unsafe public certificate input")
            pem = source.read().strip()
    if not re.fullmatch(
        rb"-----BEGIN CERTIFICATE-----\s+[A-Za-z0-9+/=\s]+-----END CERTIFICATE-----", pem
    ):
        raise ValueError("expected exactly one public certificate")
    if issuer:
        constraints = subprocess.run(
            ["openssl", "x509", "-noout", "-ext", "basicConstraints"],
            input=pem,
            capture_output=True,
            check=True,
        ).stdout
        if b"CA:TRUE" not in constraints:
            raise ValueError("issuer certificate must be a CA")
    der = subprocess.run(
        ["openssl", "x509", "-outform", "DER"], input=pem, capture_output=True, check=True
    ).stdout
    return base64.b64encode(der).decode()


def panel_site(host):
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    if not re.fullmatch(rf"(?:{label}\.)+[a-z](?:[a-z0-9-]{{0,61}}[a-z0-9])?", host):
        raise ValueError("expected a lowercase DNS hostname")
    if len(host) > 253:
        raise ValueError("hostname too long")
    return """
HOST {
    log {
        output discard
    }
    tls {$HASHI_PUBLIC_TLS:internal} {
        client_auth {
            mode require_and_verify
        }
    }
    @console path /panel/* /api/* /static/*
    handle @console {
        reverse_proxy control:8000
    }
    handle {
        respond 404
    }
}
""".replace("HOST", host)


def render(host, issuer, leaves, command):
    def caddy(args, data):
        return subprocess.run(command + args, input=data, capture_output=True, check=True).stdout

    base = Path(__file__).with_name("Caddyfile").read_text()
    adapt = ["adapt", "--config", "/dev/stdin", "--adapter", "caddyfile"]
    existing = json.loads(caddy(adapt, base.encode()))

    def check_names(value):
        if isinstance(value, dict):
            for item in value.values():
                check_names(item)
        elif isinstance(value, list):
            for item in value:
                check_names(item)
        elif isinstance(value, str) and value.lower().rstrip(".") == host:
            raise ValueError("panel hostname collides with existing configuration")

    check_names(existing)
    cfg = json.loads(caddy(adapt, (base + panel_site(host)).encode()))
    cfg["apps"]["tls"]["session_tickets"] = {"disabled": True}
    servers = cfg["apps"]["http"]["servers"].values()
    (public,) = [s for s in servers if ":443" in s["listen"]]
    public["strict_sni_host"] = True
    (policy,) = [
        p for p in public["tls_connection_policies"] if p.get("match", {}).get("sni") == [host]
    ]
    auth = policy["client_authentication"]
    auth["ca"] = {"provider": "inline", "trusted_ca_certs": [certificate(issuer, issuer=True)]}
    # An empty leaf verifier rejects every leaf. Never drop the verifier.
    if leaves:
        auth["trusted_leaf_certs"] = [certificate(path) for path in leaves]
    else:
        auth["verifiers"] = [{"verifier": "leaf"}]
    data = json.dumps(cfg).encode()
    caddy(["validate", "--config", "/dev/stdin"], data)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hostname")
    parser.add_argument("issuer", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--leaf", type=Path, action="append", default=[])
    parser.add_argument("--caddy", nargs=argparse.REMAINDER, default=["caddy"])
    args = parser.parse_args()
    policy = render(args.hostname, args.issuer, args.leaf, args.caddy)
    write_candidate(args.output, policy)
