"""One disposable client process. Only its exit category leaves the stand."""

import base64
import hashlib
import http.client
import json
import socket
import ssl
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization.pkcs12 import load_key_and_certificates

panel = "panel.example.test"
public = "sub.example.test"


def probe(data):
    context = ssl.create_default_context(cadata=data["root"])
    requested = []

    def observe(connection, direction, version, kind, message, payload):
        if direction == "read" and message.name == "CERTIFICATE_REQUEST":
            requested.append(True)

    context._msg_callback = observe
    if data["identity"]:
        key, cert, _ = load_key_and_certificates(
            base64.b64decode(data["identity"]), data["password"].encode()
        )
        with tempfile.TemporaryDirectory() as directory:
            pem = Path(directory) / "device.pem"
            pem.write_bytes(
                cert.public_bytes(serialization.Encoding.PEM)
                + key.private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.PKCS8,
                    serialization.NoEncryption(),
                )
            )
            context.load_cert_chain(pem)

    cookie = ""

    def ask(host, path, method="GET", body=None, authority=None, port=None):
        destination = host if host in ("127.0.0.1", "127.0.0.2") else "127.0.0.1"
        with socket.create_connection((destination, port or data["port"]), timeout=8) as raw:
            with context.wrap_socket(raw, server_hostname=host) as stream:
                conn = http.client.HTTPConnection(host)
                conn.sock = stream
                headers = {"Host": authority or host, "Cookie": cookie}
                if isinstance(body, dict):
                    body = json.dumps(body)
                    headers["Content-Type"] = "application/json"
                elif body:
                    headers["Content-Type"] = "application/x-www-form-urlencoded"
                conn.request(method, path, body, headers)
                reply = conn.getresponse()
                return reply.status, reply.read(), reply.getheader("Set-Cookie", "").split(";")[0]

    mode = data["mode"]
    if mode == "deny":
        try:
            ask(panel, "/panel/login")
        except ssl.SSLError as error:
            assert error.reason in {
                "TLSV13_ALERT_CERTIFICATE_REQUIRED",
                "SSLV3_ALERT_BAD_CERTIFICATE",
                "TLSV1_ALERT_UNKNOWN_CA",
                "SSLV3_ALERT_CERTIFICATE_UNKNOWN",
            }
            return
        raise AssertionError
    if mode == "active":
        assert ask(panel, "/panel/login")[0] == 200
        path = "/api/users/" + data["user"]
        assert ask(panel, path, "PATCH", {"link_limit": data["limit"]})[0] == 401
        status, _, cookie = ask(panel, "/panel/login", "POST", urlencode(data["login"]))
        assert status == 303 and cookie
        assert ask(panel, path, "PATCH", {"link_limit": data["limit"]})[0] == 200
        assert (
            next(u for u in json.loads(ask(panel, "/api/users")[1]) if u["id"] == data["user"])[
                "effective_link_limit"
            ]
            == data["limit"]
        )
        return
    if mode == "seed":
        status, _, cookie = ask(
            "127.0.0.1", "/panel/login", "POST", urlencode(data["login"]), port=9443
        )
        assert status == 303 and cookie
        status, body, _ = ask("127.0.0.1", "/api/users", "POST", {"nickname": "stand"}, port=9443)
        assert status == 201
        user = json.loads(body)["id"]
        status, body, _ = ask("127.0.0.1", f"/api/users/{user}/subscription", port=9443)
        assert status == 200
        data["path"] = urlsplit(json.loads(body)["url"]).path
        cookie = ""
    status, body, _ = ask(public, data["path"])
    assert status == 200 and panel.encode() not in body and not requested
    digest = hashlib.sha256(body).hexdigest()
    assert ask(public, "/panel/login")[0] == 404
    if mode not in ("seed", "default"):
        assert ask(public, "/panel/login", authority=panel)[0] == 421
    assert not data["identity"]
    for private_host in ("127.0.0.1", "127.0.0.2"):
        assert ask(private_host, "/panel/login", port=9443)[0] == 200
    if mode == "seed":
        print(json.dumps({"user": user, "path": data["path"], "digest": digest}))
    else:
        assert data["digest"] == digest


if __name__ == "__main__":
    try:
        probe(json.load(sys.stdin))
    except Exception:
        sys.exit(1)
