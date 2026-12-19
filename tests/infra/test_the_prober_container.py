"""M43.1 — the prober container: shape, pins, and what it understands.

WHAT: the `prober` compose service, its Dockerfile and ``deploy/prober/prober.py``.
WHY:  ADR 0002 / HW-26. The in-tunnel client lives in a container of its own, publishes
      nothing, holds no secret of ours, keeps no log, and runs the versions the fleet
      already runs. Each of those is invisible until the day it is wrong.
HOW:  the compose file and the Dockerfile are parsed, not built; the service's own pure
      functions are loaded from the file and fed the URIs the control plane's real
      renderers produce, so a client entry the prober cannot read fails here.
"""

import http.client
import importlib.util
import json
import pathlib
import re
import socket
import threading

import pytest
import yaml

from edge.bootstrap.node_stack import AMNEZIAWG_IMAGE, XRAY_IMAGE
from edge.node import Credential, NodeView
from edge.registry import profile

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "deploy"
COMPOSE = DEPLOY / "docker-compose.yml"
DOCKERFILE = DEPLOY / "docker" / "prober.Dockerfile"
SOURCE = DEPLOY / "prober" / "prober.py"


def service() -> dict:
    return yaml.safe_load(COMPOSE.read_text())["services"]["prober"]


def load_prober():
    spec = importlib.util.spec_from_file_location("hashi_prober", SOURCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_prober_publishes_nothing_and_is_off_by_default() -> None:
    """HW-26: reached only over the compose network, and only when the profile is on."""
    prober = service()
    assert "ports" not in prober
    assert prober["expose"], "nothing says which port the control plane may reach"
    assert prober["profiles"] == ["prober"]
    assert prober.get("network_mode") is None
    assert "env_file" not in prober, "secrets reach containers through env_file, not here"


def test_the_prober_has_only_the_capability_it_needs() -> None:
    """ADR 0002: NET_ADMIN and /dev/net/tun here, so the control container needs neither."""
    prober = service()
    assert prober["cap_drop"] == ["ALL"]
    assert prober["cap_add"] == ["NET_ADMIN"]
    assert prober["devices"] == ["/dev/net/tun:/dev/net/tun"]
    assert prober["read_only"] is True
    # amneziawg-go creates /var/run/amneziawg/<if>.sock; on a read-only root it dies
    # ("mkdir /var/run/amneziawg: read-only file system"), measured on the built image.
    assert {"/tmp", "/run"} <= set(prober["tmpfs"])
    assert "no-new-privileges:true" in prober["security_opt"]
    assert not prober.get("privileged")
    control = yaml.safe_load(COMPOSE.read_text())["services"]["control"]
    assert "cap_add" not in control and "devices" not in control


def test_the_prober_keeps_no_log() -> None:
    """HW-22: its requests name a credential and a destination; the engine keeps no log."""
    assert service()["logging"] == {"driver": "none"}


def test_the_prober_holds_no_secret_of_ours() -> None:
    """ADR 0002: no secret key, token or database credential is passed to it."""
    environment = service()["environment"]
    assert set(environment) == {"PROBER_PORT", "PROBER_STEP_TIMEOUT"}
    assert not any(
        word in name for name in environment for word in ("SECRET", "TOKEN", "PASSWORD")
    )


def test_the_control_plane_is_given_the_prober_address_and_no_default_fetch_url() -> None:
    """HW-1/HW-26: both URLs are the operator's; neither has a value written in this file."""
    environment = yaml.safe_load(COMPOSE.read_text())["services"]["control"]["environment"]
    assert environment["HASHI_PROBER_URL"] == "${HASHI_PROBER_URL:-}"
    assert environment["HASHI_PROBE_FETCH_URL"] == "${HASHI_PROBE_FETCH_URL:-}"
    example = (ROOT / ".env.example").read_text()
    assert re.search(r"^HASHI_PROBE_FETCH_URL=$", example, re.M), "the example gives it a value"
    assert re.search(r"^HASHI_PROBER_URL=$", example, re.M)


def test_the_image_runs_the_versions_the_fleet_already_runs() -> None:
    """ADR 0002: both clients are the pins in ``edge.bootstrap.node_stack``."""
    text = DOCKERFILE.read_text()
    base = re.findall(r"^FROM\s+(\S+)", text, re.M)
    copied = re.findall(r"^COPY\s+--from=(\S+)\s", text, re.M)
    assert base == [AMNEZIAWG_IMAGE]
    assert copied == [XRAY_IMAGE]
    for image in base + copied:
        tag = image.rsplit(":", 1)[1]
        assert tag != "latest" and "." in tag, f"{image} is not pinned to a patch version"


def test_the_build_copies_only_the_service_and_no_secret() -> None:
    """The context is the repo root, so the Dockerfile must name what it takes."""
    copies = re.findall(r"^COPY\s+(?!--from)(\S+)\s", DOCKERFILE.read_text(), re.M)
    assert copies == ["deploy/prober/prober.py"]
    assert "ARG" not in DOCKERFILE.read_text()


def test_the_service_writes_no_log_and_names_no_address() -> None:
    """HW-22/HW-1: no logging, no print, no URL or address written into the source."""
    code = SOURCE.read_text()
    assert not re.search(r"^\s*(import|from)\s+logging", code, re.M)
    assert not re.search(r"\bprint\(", code)
    assert not re.search(r"https?://", code)
    # Loopback (the SOCKS inbound) and the wildcard the service listens on INSIDE its
    # container are the two addresses that are not a node's; nothing is published, so the
    # wildcard is reachable only on the compose network.
    allowed = code.replace("127.0.0.1", "").replace("0.0.0.0", "")
    assert not re.search(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", allowed)


# --- what it can read -----------------------------------------------------------------------

NODE = NodeView(
    id="n", address="192.0.2.10", location_label="Test", display_name="leaf", resolver=None
)
CREDENTIAL = Credential(subject="11111111-2222-4333-8444-555555555555")


def uri_for(name: str, params: dict) -> str:
    return profile(name).profile.render_client(NODE, params, CREDENTIAL).entry


REALITY = {
    "port": 8443,
    "server_names": ["www.example.com"],
    "fingerprint": "chrome",
    "public_key": "PUBKEY",
    "short_id": "abcd1234",
}


def test_it_reads_the_reality_entry_the_control_plane_sends() -> None:
    """HW-4: the URI the real renderer makes becomes an Xray client the server accepts."""
    prober = load_prober()
    config = prober.xray_config_from_uri(uri_for("vless-reality", REALITY), socks_port=1080)

    out = config["outbounds"][0]
    vnext = out["settings"]["vnext"][0]
    assert (vnext["address"], vnext["port"]) == ("192.0.2.10", 8443)
    assert vnext["users"][0]["id"] == CREDENTIAL.subject
    assert vnext["users"][0]["flow"] == "xtls-rprx-vision"
    assert out["streamSettings"]["security"] == "reality"
    reality = out["streamSettings"]["realitySettings"]
    assert (reality["serverName"], reality["publicKey"], reality["shortId"]) == (
        "www.example.com",
        "PUBKEY",
        "abcd1234",
    )
    assert config["inbounds"][0]["listen"] == "127.0.0.1"
    assert config["log"]["loglevel"] == "none"


def test_it_reads_the_xhttp_and_websocket_entries_too() -> None:
    """HW-4: every VLESS transport in the image has a client shape here."""
    prober = load_prober()
    xhttp = prober.xray_config_from_uri(
        uri_for(
            "vless-xhttp",
            {**REALITY, "xhttp_path_secret": "s" * 16, "mode": "auto"},
        ),
        socks_port=1,
    )["outbounds"][0]["streamSettings"]
    assert xhttp["network"] == "xhttp"
    assert xhttp["xhttpSettings"]["mode"] == "auto"
    assert xhttp["xhttpSettings"]["path"].startswith("/")

    ws = prober.xray_config_from_uri(
        uri_for(
            "vless-ws-tls",
            {"port": 443, "server_name": "ws.example.com", "ws_path_secret": "w" * 16},
        ),
        socks_port=1,
    )["outbounds"][0]["streamSettings"]
    assert ws["network"] == "ws"
    assert ws["security"] == "tls"
    assert ws["wsSettings"]["headers"]["Host"] == "ws.example.com"


@pytest.mark.parametrize(
    "uri", ["http://x@h:1", "vless://h:1", "vless://u@h", "vless://u@h:1?type=grpc",
            "vless://u@h:1?security=weird"],
)
def test_an_entry_it_cannot_make_a_client_of_is_refused(uri: str) -> None:
    prober = load_prober()
    with pytest.raises(prober.Refused):
        prober.xray_config_from_uri(uri, socks_port=1)


def test_a_client_file_is_reduced_to_what_a_container_can_bring_up() -> None:
    """HW-4: DNS and hooks go, no route is installed, the address is kept."""
    prober = load_prober()
    original = (
        "[Interface]\nPrivateKey = K\nAddress = 10.44.0.7/24\nMTU = 1280\nDNS = 192.0.2.53\n"
        "PostUp = something\nJc = 4\n\n[Peer]\nPublicKey = P\nAllowedIPs = 0.0.0.0/0, ::/0\n"
        "Endpoint = 192.0.2.10:51820\n"
    )

    config, address = prober.wg_config_for_a_container(original)

    assert address == "10.44.0.7/24"
    assert "DNS" not in config and "PostUp" not in config
    assert config.splitlines()[1] == "Table = off"
    assert "Jc = 4" in config and "Endpoint = 192.0.2.10:51820" in config
    with pytest.raises(prober.Refused):
        prober.wg_config_for_a_container("[Interface]\nPrivateKey = K\n")


def test_the_exit_address_is_the_body_when_it_is_an_address_and_nothing_otherwise() -> None:
    prober = load_prober()
    assert prober.exit_address_of("192.0.2.5\n") == "192.0.2.5"
    assert prober.exit_address_of("2001:db8::1") == "2001:db8::1"
    assert prober.exit_address_of("<html>blocked</html>") is None
    assert prober.exit_address_of(None) is None


def serve(body: bytes, status: str = "200 OK"):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)

    def run() -> None:
        connection, _ = listener.accept()
        connection.recv(4096)
        connection.sendall(
            f"HTTP/1.1 {status}\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body
        )
        connection.close()
        listener.close()

    threading.Thread(target=run, daemon=True).start()
    return listener.getsockname()[1]


def test_a_fetch_returns_the_body_and_only_on_a_200() -> None:
    """HW-4: a page that answers is a fetch; an error page is not one."""
    prober = load_prober()
    cases = ((b"192.0.2.5\n", "200 OK", "192.0.2.5"), (b"no", "403 No", None))
    for body, status, expected in cases:
        port = serve(body, status)
        got = prober.fetch_text(
            "http://fetch.invalid/ip",
            lambda host, p, port=port: socket.create_connection(("127.0.0.1", port)),
            2,
        )
        assert got == expected


def test_the_service_answers_the_documented_shape_and_logs_nothing(capfd) -> None:
    """HW-26: POST /tunnel -> {fetched, exit_address}; a malformed one is a 400; no output."""
    prober = load_prober()
    seen = {}

    def fake_tunnel(request, *, timeout):
        seen.update(request)
        if request["format"] == "nope":
            raise prober.Refused
        return {"fetched": True, "exit_address": "192.0.2.5"}

    prober.open_tunnel = fake_tunnel
    server = prober.http.server.ThreadingHTTPServer(("127.0.0.1", 0), prober.make_handler(1))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]

        def post(path, payload):
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            connection.request("POST", path, body=json.dumps(payload))
            response = connection.getresponse()
            return response.status, response.read()

        good = {"format": "v1-uri-list", "content": "SECRET", "fetch_url": "u"}
        status, body = post("/tunnel", good)
        assert status == 200
        assert json.loads(body) == {"fetched": True, "exit_address": "192.0.2.5"}
        assert post("/tunnel", {"format": "nope", "content": "SECRET", "fetch_url": "u"})[0] == 400
        assert post("/elsewhere", {})[0] == 404
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        connection.request("GET", "/healthz")
        assert connection.getresponse().status == 200
    finally:
        server.shutdown()
        server.server_close()
    captured = capfd.readouterr()
    assert captured.out == "" and captured.err == "", "the service wrote output for a request"


def test_a_failure_before_the_tunnel_is_a_503_and_not_a_failed_fetch() -> None:
    """HW-9: a prober that could not do its own part says so, and is not read as "no"."""
    prober = load_prober()
    outcomes = {"unasked": prober.NotAsked}

    def fake_tunnel(request, *, timeout):
        raise outcomes[request["format"]]

    prober.open_tunnel = fake_tunnel
    server = prober.http.server.ThreadingHTTPServer(("127.0.0.1", 0), prober.make_handler(1))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
        connection.request(
            "POST",
            "/tunnel",
            body=json.dumps({"format": "unasked", "content": "c", "fetch_url": "u"}),
        )
        assert connection.getresponse().status == 503
    finally:
        server.shutdown()
        server.server_close()


def test_a_name_that_will_not_resolve_here_is_not_a_dead_tunnel() -> None:
    """HW-9: the panel host's own DNS failing says nothing about the node."""
    prober = load_prober()
    with pytest.raises(prober.NotAsked):
        prober.through_awg(
            "[Interface]\nAddress = 10.0.0.2/32\n[Peer]\nPublicKey = P\n",
            "https://no-such-name.invalid/ip",
            timeout=1,
        )


def test_the_fetch_is_http_one_point_zero_so_the_body_is_never_chunked() -> None:
    """HW-5: a chunked body would start with a hex size and the exit address would read as none."""
    prober = load_prober()
    seen = []

    def serve_once():
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)

        def run() -> None:
            connection, _ = listener.accept()
            seen.append(connection.recv(4096))
            connection.sendall(b"HTTP/1.0 200 OK\r\n\r\n192.0.2.5\n")
            connection.close()
            listener.close()

        threading.Thread(target=run, daemon=True).start()
        return listener.getsockname()[1]

    port = serve_once()
    prober.fetch_text(
        "http://fetch.invalid/ip", lambda h, p: socket.create_connection(("127.0.0.1", port)), 2
    )
    assert seen[0].startswith(b"GET /ip HTTP/1.0\r\n")


def test_complete_fetch_does_not_wait_for_the_tunnel_to_close():
    """HW-4 HW-5: a complete length-framed answer finishes with the tunnel still open."""
    prober = load_prober()
    reader, writer = socket.socketpair()
    with reader, writer:
        writer.sendall(b"HTTP/1.0 200 OK\r\nContent-Length: 9\r\n\r\n192.0.2.5")
        assert prober.fetch_text("http://fetch.invalid/", lambda *_: reader, 0.1) == "192.0.2.5"


def test_truncated_length_framed_fetch_is_a_failure():
    """HW-4: a valid-looking exit address in a partial response does not complete the fetch."""
    prober = load_prober()
    reader, writer = socket.socketpair()
    with reader, writer:
        writer.sendall(b"HTTP/1.0 200 OK\r\nContent-Length: 12\r\n\r\n192.0.2.5")
        writer.shutdown(socket.SHUT_WR)
        assert prober.fetch_text("http://fetch.invalid/", lambda *_: reader, 0.1) is None


def test_socks_connect_consumes_fragmented_reply_without_consuming_http(monkeypatch):
    """HW-4: the HTTP response starts after the complete SOCKS reply on a byte stream."""
    prober = load_prober()
    response = iter(bytes.fromhex("0500 05000003 03") + b"abc" + b"\0\0HTTP")

    class Fragmented:
        def recv(self, _size):
            return bytes([next(response)])

        def sendall(self, _data):
            pass

    sock = Fragmented()
    monkeypatch.setattr(socket, "create_connection", lambda *args, **kwargs: sock)
    assert prober._socks5_connect(1, "control", 80, 1) is sock
    assert bytes(response) == b"HTTP"
