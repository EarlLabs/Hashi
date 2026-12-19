"""The prober: opens a real tunnel as a client and fetches a URL through it — M43.1.

WHAT: a small HTTP service that answers ``POST /tunnel`` with ``{"fetched", "exit_address"}``
      for one tunnel at a time, and ``GET /healthz``. It is the in-tunnel half of the node
      health watch; the other side of the same contract is
      ``control/app/services/prober.py``.
WHY:  ADR 0002. The protocol clients (Xray, amneziawg-go) and the NET_ADMIN they need run in
      this container, so a bug in one of them reaches only what this container holds. It
      takes a client entry in and gives two facts back.
HOW:  two formats, named by the value of ``edge.registry.SubscriptionFormat``:

      * ``v1-uri-list`` — one ``vless://`` URI. Turned into an Xray client config with a
        loopback SOCKS inbound, Xray started on it, and the URL fetched through SOCKS5
        with the NAME sent to the proxy, so the lookup happens on the far side of the
        tunnel and not here.
      * ``client-config-file`` — a wg-quick style file. Stripped of what ``awg-quick``
        cannot use in a container (DNS, hooks, routes), brought up under a throwaway
        interface name, and ONE host route for the fetch address is pointed into it, so
        the container's own default route and every other flow are untouched.

      THREE ANSWERS. ``fetched: true`` and ``fetched: false`` are only given once the tunnel
      was up and a fetch went through it, or failed through it. Anything this container
      itself could not do first (resolve the fetch name, bring an interface up, install the
      route, start Xray) is a 503, which says only that this container could not try.

      The exit address is the body of the fetched URL, which is expected to be a plain
      address. A body that is not one leaves ``exit_address`` null while ``fetched`` stays
      true: the fetch worked and nothing can be said about the address.

      NOTHING IS LOGGED. The request carries a credential and a destination, the child
      processes are started with their output discarded, Xray's own log is off in the
      config it is given, and the HTTP server's access line is silenced. The only thing
      that ever leaves this process is the two-field answer. There is no ``logging`` and
      no ``print`` in this file, and ``tests/infra`` holds it to that.

      Standard library only, on purpose: this image adds no Python dependency.
"""

import contextlib
import http.client
import http.server
import ipaddress
import json
import os
import secrets
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import urllib.parse

# The two formats this service understands, as ``SubscriptionFormat`` values.
URI_FORMAT = "v1-uri-list"
FILE_FORMAT = "client-config-file"

# Keys a wg-quick file may carry that a container's awg-quick cannot or must not act on.
# ``Table`` is removed and re-added as ``off`` below so no route is installed for us.
WG_DROPPED_KEYS = {"dns", "preup", "postup", "predown", "postdown", "saveconfig", "table"}

MAX_BODY = 64 * 1024
MAX_FETCH_BYTES = 4096


class Refused(Exception):
    """The request cannot be turned into a tunnel at all. Carries no text on purpose."""


class NotAsked(Exception):
    """This container failed before a single byte went through the tunnel.

    The third answer. A local DNS lookup, an interface that would not come up, a route
    that would not install, an Xray that never listened: each says nothing about the node,
    and ``fetched: false`` would claim the tunnel was tried and failed. It is answered with
    a 503.
    """


# --- turning a client entry into a client config -------------------------------------------


def xray_config_from_uri(uri: str, *, socks_port: int) -> dict:
    """An Xray client config with one loopback SOCKS inbound for one ``vless://`` URI."""
    parsed = urllib.parse.urlsplit(uri)
    if parsed.scheme != "vless" or not parsed.hostname or not parsed.port or not parsed.username:
        raise Refused
    query = {k: v[-1] for k, v in urllib.parse.parse_qs(parsed.query).items()}
    network = query.get("type", "tcp")
    security = query.get("security", "none")

    stream: dict = {"network": network, "security": security}
    if security == "reality":
        stream["realitySettings"] = {
            "serverName": query.get("sni", ""),
            "fingerprint": query.get("fp", "chrome"),
            "publicKey": query.get("pbk", ""),
            "shortId": query.get("sid", ""),
        }
    elif security == "tls":
        stream["tlsSettings"] = {"serverName": query.get("sni", "")}
    elif security != "none":
        raise Refused
    if network == "xhttp":
        stream["xhttpSettings"] = {
            "path": query.get("path", "/"),
            "mode": query.get("mode", "auto"),
        }
    elif network == "ws":
        stream["wsSettings"] = {
            "path": query.get("path", "/"),
            "headers": {"Host": query.get("host", query.get("sni", ""))},
        }
    elif network != "tcp":
        raise Refused

    user = {
        "id": urllib.parse.unquote(parsed.username),
        "encryption": query.get("encryption", "none"),
    }
    if query.get("flow"):
        user["flow"] = query["flow"]
    return {
        "log": {"loglevel": "none", "access": "none", "error": "none"},
        "inbounds": [
            {
                "listen": "127.0.0.1",
                "port": socks_port,
                "protocol": "socks",
                "settings": {"udp": False},
            }
        ],
        "outbounds": [
            {
                "protocol": "vless",
                "settings": {
                    "vnext": [{"address": parsed.hostname, "port": parsed.port, "users": [user]}]
                },
                "streamSettings": stream,
            }
        ],
    }


def wg_config_for_a_container(text: str) -> tuple[str, str]:
    """A client file reduced to what ``awg-quick`` can bring up here, and its Address line.

    Returns ``(config, address)``. ``Table = off`` is written into [Interface] so the file
    installs no route; the one route this service wants is added by hand afterwards.
    """
    kept: list[str] = []
    address = ""
    section = ""
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("["):
            section = line.lower()
            kept.append(raw)
            if section == "[interface]":
                kept.append("Table = off")
            continue
        key = line.partition("=")[0].strip().lower()
        if not line or line.startswith("#"):
            continue
        if section == "[interface]" and key == "address":
            address = line.partition("=")[2].strip()
        if key in WG_DROPPED_KEYS:
            continue
        kept.append(raw)
    if not address:
        raise Refused
    return "\n".join(kept) + "\n", address


# --- fetching ------------------------------------------------------------------------------


def _socks5_connect(proxy_port: int, host: str, port: int, timeout: float) -> socket.socket:
    """A socket to ``host:port`` through a loopback SOCKS5 proxy, the NAME sent to it."""
    sock = socket.create_connection(("127.0.0.1", proxy_port), timeout=timeout)
    def receive(size: int) -> bytes:
        data = bytearray()
        while len(data) < size:
            part = sock.recv(size - len(data))
            if not part:
                raise OSError
            data.extend(part)
        return bytes(data)

    try:
        sock.sendall(b"\x05\x01\x00")
        if receive(2) != b"\x05\x00":
            raise OSError
        name = host.encode("idna")
        sock.sendall(b"\x05\x01\x00\x03" + bytes([len(name)]) + name + port.to_bytes(2, "big"))
        reply = receive(4)
        if reply[:3] != b"\x05\x00\x00":
            raise OSError
        if reply[3] == 3:
            size = receive(1)[0]
        elif reply[3] in (1, 4):
            size = 4 if reply[3] == 1 else 16
        else:
            raise OSError
        receive(size + 2)
    except BaseException:
        sock.close()
        raise
    return sock


# HTTP/1.0 below, on purpose: a 1.0 request cannot be answered with chunked transfer
# encoding, so the body is the address and not a hex chunk size in front of it.
def fetch_text(url: str, connect, timeout: float) -> str | None:
    """GET ``url`` over a socket ``connect(host, port)`` makes. The body, or ``None``."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        sock = connect(parts.hostname, port)
        with contextlib.ExitStack() as stack:
            stack.enter_context(sock)
            sock.settimeout(timeout)
            if parts.scheme == "https":
                sock = stack.enter_context(
                    ssl.create_default_context().wrap_socket(sock, server_hostname=parts.hostname)
                )
            path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            sock.sendall(
                f"GET {path} HTTP/1.0\r\nHost: {parts.netloc}\r\n"
                "Accept: text/plain\r\n\r\n".encode()
            )
            with http.client.HTTPResponse(sock) as response:
                response.begin()
                if response.status != 200:
                    return None
                length = response.length
                body = response.read(MAX_FETCH_BYTES)
                if length is not None and len(body) != min(length, MAX_FETCH_BYTES):
                    return None
    except (OSError, http.client.HTTPException, UnicodeError):
        return None
    return body.decode("ascii", "replace").strip()


def exit_address_of(body: str | None) -> str | None:
    """The body as an address, or ``None`` when it is not one."""
    if body is None:
        return None
    first = body.split()[0] if body.split() else ""
    try:
        return str(ipaddress.ip_address(first))
    except ValueError:
        return None


# --- running a tunnel ----------------------------------------------------------------------


def _quiet(*argv: str, **kwargs) -> subprocess.CompletedProcess:
    """Run a command with every stream discarded, so nothing it prints can be kept."""
    return subprocess.run(  # noqa: S603 - argv is built here, never from the request
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        **kwargs,
    )


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def through_xray(uri: str, url: str, *, timeout: float) -> tuple[bool, str | None]:
    port = _free_port()
    config = xray_config_from_uri(uri, socks_port=port)
    workdir = tempfile.mkdtemp(prefix="prober-")
    process = None
    try:
        path = os.path.join(workdir, "client.json")
        with open(path, "w", opener=lambda p, f: os.open(p, f, 0o600)) as handle:
            json.dump(config, handle)
        process = subprocess.Popen(  # noqa: S603
            ["xray", "run", "-config", path],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with contextlib.suppress(OSError):
                socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
                break
            time.sleep(0.2)
        else:
            raise NotAsked
        body = fetch_text(url, lambda h, p: _socks5_connect(port, h, p, timeout), timeout)
        return body is not None, exit_address_of(body)
    finally:
        if process is not None:
            process.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(timeout=5)
            if process.poll() is None:
                process.kill()
        shutil.rmtree(workdir, ignore_errors=True)


def through_awg(config_text: str, url: str, *, timeout: float) -> tuple[bool, str | None]:
    config, _ = wg_config_for_a_container(config_text)
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise Refused
    try:
        target = socket.getaddrinfo(parts.hostname, None, socket.AF_INET)[0][4][0]
    except OSError:
        raise NotAsked from None
    name = "prb" + secrets.token_hex(3)
    workdir = tempfile.mkdtemp(prefix="prober-")
    path = os.path.join(workdir, f"{name}.conf")
    up = False
    try:
        with open(path, "w", opener=lambda p, f: os.open(p, f, 0o600)) as handle:
            handle.write(config)
        try:
            up = _quiet("awg-quick", "up", path, timeout=timeout + 15).returncode == 0
        except subprocess.TimeoutExpired:
            up = False
        if not up:
            raise NotAsked
        if _quiet("ip", "route", "replace", f"{target}/32", "dev", name).returncode != 0:
            raise NotAsked
        body = fetch_text(
            url, lambda h, p: socket.create_connection((target, p), timeout=timeout), timeout
        )
        return body is not None, exit_address_of(body)
    finally:
        # A teardown that hangs must not replace the answer already worked out above.
        with contextlib.suppress(subprocess.TimeoutExpired):
            _quiet("awg-quick", "down", path, timeout=30)
        shutil.rmtree(workdir, ignore_errors=True)


def open_tunnel(request: dict, *, timeout: float) -> dict:
    """One request in, the two-field answer out."""
    shape, content, url = request.get("format"), request.get("content"), request.get("fetch_url")
    if not all(isinstance(v, str) and v for v in (shape, content, url)):
        raise Refused
    if shape == URI_FORMAT:
        fetched, exit_address = through_xray(content, url, timeout=timeout)
    elif shape == FILE_FORMAT:
        fetched, exit_address = through_awg(content, url, timeout=timeout)
    else:
        raise Refused
    return {"fetched": fetched, "exit_address": exit_address}


# --- the service ---------------------------------------------------------------------------

# One tunnel at a time: they share a routing table and a CPU.
_ONE_AT_A_TIME = threading.Lock()


def make_handler(timeout: float):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:  # silences the access line
            return

        def _send(self, status: int, body: dict) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            self._send(200, {"ok": True}) if self.path == "/healthz" else self._send(404, {})

        def do_POST(self) -> None:
            if self.path != "/tunnel":
                return self._send(404, {})
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= MAX_BODY:
                    return self._send(400, {})
                request = json.loads(self.rfile.read(length))
                with _ONE_AT_A_TIME:
                    answer = open_tunnel(request, timeout=timeout)
            except (Refused, ValueError, TypeError):
                return self._send(400, {})
            except NotAsked:
                return self._send(503, {})
            except Exception:  # a client that crashed is "could not ask", never a traceback
                return self._send(500, {})
            self._send(200, answer)

    return Handler


def main() -> None:
    port = int(os.environ["PROBER_PORT"])
    timeout = float(os.environ["PROBER_STEP_TIMEOUT"])
    server = http.server.ThreadingHTTPServer(("0.0.0.0", port), make_handler(timeout))  # noqa: S104
    server.serve_forever()


if __name__ == "__main__":
    main()
