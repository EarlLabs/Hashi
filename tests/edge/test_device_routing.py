"""Xray device subscriptions.

WHAT: Pin the exported tunnel and ordered device policy independently.
WHY:  A client can accept a profile and still dial the wrong tunnel or route.
HOW:  Compare decoded fixture URIs and validate both profiles with the pinned checker.
"""

import json
from urllib.parse import parse_qsl, urlsplit

import pytest

from edge.checker import validate, xray_binary
from edge.device_routing import DeviceRoutes, with_routes
from edge.direct import Destinations
from edge.egress import NOT_THE_INTERNET
from edge.registry import ConfigFormat, discover, profile

CLIENTS = ("vless-reality", "vless-xhttp")
ROUTES = DeviceRoutes(
    direct=Destinations.of(suffixes=["Example."], names=["Bücher.test"], networks=["192.0.2.0/24"]),
    never=Destinations.of(
        suffixes=["never.example"], names=["private.example"], networks=["192.0.2.8/29"]
    ),
)


@pytest.mark.parametrize("_rules", [None], ids=["RR-1 RR-12"])
def test_device_capability_is_explicit(_rules):
    """RR-1 RR-12: file transports and other clients keep their formats."""
    assert {name for name in discover() if profile(name).render_xray} == set(CLIENTS)


@pytest.fixture(params=CLIENTS)
def tunnel(request, node, transport_fixture):
    name = request.param
    transport = profile(name)
    params = transport.validate(transport_fixture(name, "params"))
    credential = transport_fixture(name, "credentials")[0]
    entry = transport.profile.render_client(node, params, credential)
    return urlsplit(entry.entry), transport.render_xray(node, params, credential)


@pytest.mark.parametrize("_rules", [None], ids=["RR-1 RR-9"])
def test_exact_connection_in_both_arrays(tunnel, _rules):
    """RR-1 RR-9: the optional split keeps every wire parameter."""
    uri, plain = tunnel
    fields = dict(parse_qsl(uri.query))
    assert "routing" not in plain
    assert plain["log"] == {"access": "none", "error": "none", "dnsLog": False, "loglevel": "none"}
    (proxy,) = plain["outbounds"]
    user = {"id": uri.username, "encryption": fields["encryption"]}
    if "flow" in fields:
        user["flow"] = fields["flow"]
    stream = {
        "network": fields["type"],
        "security": fields["security"],
        "realitySettings": {
            "serverName": fields["sni"],
            "fingerprint": fields["fp"],
            "publicKey": fields["pbk"],
            "shortId": fields["sid"],
        },
    }
    if "path" in fields:
        stream["xhttpSettings"] = {"path": fields["path"], "mode": fields["mode"]}
    assert proxy == {
        "tag": "proxy",
        "protocol": uri.scheme,
        "settings": {"vnext": [{"address": uri.hostname, "port": uri.port, "users": [user]}]},
        "streamSettings": stream,
    }
    routed = with_routes(plain, ROUTES)
    assert routed["outbounds"] == [
        proxy,
        {"tag": "refused", "protocol": "blackhole"},
        {"tag": "direct", "protocol": "freedom"},
    ]
    assert plain["outbounds"] == [proxy]
    assert "geoip:" not in json.dumps(routed) and "geosite:" not in json.dumps(routed)


@pytest.mark.parametrize("_rules", [None], ids=["RR-8"])
def test_ordered_matches(_rules):
    """RR-8: never networks precede even exact direct names and fallback is proxy."""
    routing = ROUTES.routing()
    assert routing["domainStrategy"] == "IPOnDemand"
    assert routing["rules"] == [
        {"type": "field", "outboundTag": "refused", "ip": list(NOT_THE_INTERNET)},
        {
            "type": "field",
            "outboundTag": "proxy",
            "domain": ["domain:never.example", "full:private.example"],
        },
        {"type": "field", "outboundTag": "proxy", "ip": ["192.0.2.8/29"]},
        {
            "type": "field",
            "outboundTag": "direct",
            "domain": ["domain:example", "full:xn--bcher-kva.test"],
        },
        {"type": "field", "outboundTag": "direct", "ip": ["192.0.2.0/24"]},
        {"type": "field", "outboundTag": "proxy", "network": "tcp,udp"},
    ]


@pytest.mark.parametrize("_rules", [None], ids=["RR-8 RR-9"])
def test_upstream_accepts_both_profiles(tunnel, _rules):
    """RR-8 RR-9: validate full profiles, without a mobile app."""
    if not xray_binary():
        pytest.skip("xray binary not present")
    _, plain = tunnel
    for config in (plain, with_routes(plain, ROUTES)):
        result = validate(json.dumps(config), config_format=ConfigFormat.XRAY_JSON)
        assert result.ok, result.output
