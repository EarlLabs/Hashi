"""MT-9 shared listener configuration for the isolated Linux smoke."""

import base64
import json
import sys
import uuid
from pathlib import Path

import yaml
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from edge.node import Credential, NodeView
from edge.registry import profile


def listener():
    """MT-9: render the M45 listener with Caddy as its loopback decoy."""
    key = X25519PrivateKey.generate()
    transport = profile("vless-xhttp")
    params = transport.validate(
        {
            "port": 10443,
            "decoy_host": "127.0.0.1",
            "decoy_port": 443,
            "server_names": ["sub.example.test"],
            "private_key": base64.urlsafe_b64encode(key.private_bytes_raw()).decode().rstrip("="),
            "public_key": base64.urlsafe_b64encode(key.public_key().public_bytes_raw())
            .decode()
            .rstrip("="),
            "short_id": uuid.uuid4().hex[:8],
            "xhttp_path_secret": uuid.uuid4().hex,
        }
    )
    node = NodeView(
        id=str(uuid.uuid4()),
        address="192.0.2.45",
        location_label="Testland",
        display_name="fixture",
        resolver=None,
    )
    return transport.profile.render_server(node, params, [Credential(subject=str(uuid.uuid4()))])


def test_MT_9_shared_listener():
    """MT-9: Xray receives the outer connection and sends ordinary TLS to Caddy."""
    inbound = json.loads(listener())["inbounds"][0]
    assert inbound["port"] == 10443
    reality = inbound["streamSettings"]["realitySettings"]
    assert reality.get("target", reality.get("dest")) == "127.0.0.1:443"


def test_MT_9_overlay_preserves_m45_publication():
    """MT-9: enabling panel TLS leaves the M45 host socket with Xray."""
    deploy = Path(__file__).resolve().parents[2] / "deploy"
    public = yaml.safe_load((deploy / "docker-compose.public.yml").read_text())
    overlay = yaml.safe_load((deploy / "docker-compose.panel-mtls.yml").read_text())
    assert "${HASHI_PUBLIC_TLS_PUBLISH:-443}:443" in public["services"]["caddy"]["ports"]
    assert set(overlay["services"]) == {"caddy"}
    assert "ports" not in overlay["services"]["caddy"]


if __name__ == "__main__":
    with open(sys.argv[1], "x") as output:
        output.write(listener())


def test_MT_9_requires_incoming_fatal_certificate_alert():
    """MT-3, MT-9: a reset or unrelated or outbound alert cannot prove device rejection."""
    import subprocess

    parser = Path(__file__).with_name("panel-peer-alert.awk")
    for direction, payload, expected in [
        ("<<<", "02 74", 0),
        ("<<<", "02 2a", 0),
        (">>>", "02 74", 1),
        ("<<<", "02 50", 1),
        ("<<<", "01 2a", 1),
        ("", "", 1),
    ]:
        trace = f"{direction} TLS 1.3, Alert [length 0002], fatal\n    {payload}\n"
        assert subprocess.run(["awk", "-f", parser], input=trace, text=True).returncode == expected
