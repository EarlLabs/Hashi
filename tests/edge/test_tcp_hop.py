import json
import pathlib
from dataclasses import replace

import pytest
from pydantic import ValidationError

from edge.checker import validate, xray_binary
from edge.registry import ConfigFormat, profile
from edge.relay import HopNotRenderable
from edge.tcp_hop import render_tcp_hop


@pytest.fixture(params=["vless-xhttp", "vless-reality"])
def pair(request, node, transport_fixture):
    name = request.param
    params = transport_fixture(name, "params")
    if name == "vless-xhttp":
        params = {**params, "mode": "packet-up", "xhttp_path_secret": "fixture-paired-path"}
    identity = "aaaaaaaa-0000-4000-8000-000000000057"
    args = dict(entry=replace(node, id="entry"), leaf=node, leaf_params=params, machine_id=identity)
    configs = render_tcp_hop(profile(name), **args)
    assert configs == render_tcp_hop(profile(name), **args)
    return name, node, params, identity, configs


def test_ht_5_ht_4_paired_settings(pair):
    """HT-5, HT-4: one supplied machine identity and matching wire settings."""
    name, node, params, identity, configs = pair
    entry, leaf = map(json.loads, configs)
    (outbound,) = entry["outbounds"]
    (inbound,) = leaf["inbounds"]
    (peer,) = outbound["settings"]["vnext"]
    assert peer["address"] == node.address
    assert peer["port"] == inbound["port"] == params["port"]
    (client,) = inbound["settings"]["clients"]
    assert peer["users"] == [{**client, "encryption": "none"}]
    assert client["id"] == str(identity)
    near, far = (end["streamSettings"].copy() for end in (outbound, inbound))
    dial, listen = (stream.pop("realitySettings") for stream in (near, far))
    assert near == far
    assert dial["serverName"] in listen["serverNames"]
    assert dial["shortId"] in listen["shortIds"]
    assert dial["publicKey"] == params["public_key"]
    assert listen["privateKey"] == params["private_key"]
    assert params["private_key"] not in configs[0]
    assert listen["dest"] == f"{params['decoy_host']}:{params['decoy_port']}"
    if name == "vless-xhttp":
        assert near["network"] == "xhttp"
        assert (
            near["xhttpSettings"]
            == far["xhttpSettings"]
            == {"path": "/fixture-paired-path", "mode": "packet-up"}
        )
        assert "flow" not in client
    else:
        assert near["network"] == "tcp" and client["flow"] == "xtls-rprx-vision"


def test_ht_5_xray_accepts_each_end(pair):
    """HT-5: upstream config validation only, with no traffic or stand claim."""
    if xray_binary() is None:
        pytest.skip("xray binary not present")
    for config in pair[-1]:
        assert validate(config, config_format=ConfigFormat.XRAY_JSON).ok


def test_ht_5_ht_7_shared_and_dedicated_pairs_are_independent(pair, node):
    """HT-5, HT-7: each render uses only its supplied leaf, port and identity."""
    name, _, params, identity, shared = pair
    dedicated_leaf = replace(node, id="dedicated", address="192.0.2.57")
    other_id = "bbbbbbbb-0000-4000-8000-000000000057"
    dedicated = render_tcp_hop(
        profile(name),
        entry=replace(node, id="entry"),
        leaf=dedicated_leaf,
        leaf_params={**params, "port": 50457},
        machine_id=other_id,
    )
    (peer,) = json.loads(dedicated[0])["outbounds"][0]["settings"]["vnext"]
    assert (peer["address"], peer["port"]) == (dedicated_leaf.address, 50457)
    for config in dedicated:
        assert str(other_id) in config and str(identity) not in config
    for config in shared:
        assert str(other_id) not in config


@pytest.mark.parametrize("name", ["vless-reality", "vless-xhttp"])
@pytest.mark.parametrize(
    "invalid",
    [
        "self",
        "entry",
        "leaf",
        "port",
        "wireguard",
        "amneziawg",
        "machine_id",
    ],
)
def test_ht_3_ht_5_invalid_pair(invalid, name, node, transport_fixture):
    """HT-3, HT-5: reject invalid render inputs before returning a pair."""
    entry = replace(node, id="entry")
    params = transport_fixture(name, "params")
    machine_id = "aaaaaaaa-0000-4000-8000-000000000057"
    error = HopNotRenderable
    if invalid == "self":
        entry = node
    elif invalid == "entry":
        entry = replace(entry, address="bad/address")
    elif invalid == "leaf":
        node = replace(node, address="bad/address")
    elif invalid == "port":
        params = {**params, "port": 65536}
        error = ValidationError
    elif invalid == "machine_id":
        machine_id = "invalid"
    else:
        name = invalid
    with pytest.raises(error):
        render_tcp_hop(
            profile(name), entry=entry, leaf=node, leaf_params=params, machine_id=machine_id
        )


def test_ht_5_ht_6_leaf_refuses_before_direct(pair):
    """HT-5, HT-6: the leaf applies the existing DNS-aware public destination policy."""
    name, _, _, _, configs = pair
    leaf = json.loads(configs[1])
    golden = pathlib.Path(__file__).parent / "golden" / f"{name}-server.json"
    existing = json.loads(golden.read_text())
    assert leaf["inbounds"][0]["tag"] == existing["inbounds"][0]["tag"]
    assert leaf["routing"] == existing["routing"]
    assert leaf["outbounds"] == existing["outbounds"]


@pytest.mark.parametrize("name", ["vless-reality", "vless-xhttp"])
def test_ht_5_render_without_filesystem(name, node, transport_fixture, monkeypatch):
    """HT-5: profile discovery finishes before rendering either endpoint."""
    transport = profile(name)
    params = transport_fixture(name, "params")

    def denied(*args, **kwargs):
        pytest.fail("filesystem access during hop rendering")

    with monkeypatch.context() as guard:
        for operation in (
            "os.listdir",
            "os.scandir",
            "os.stat",
            "os.open",
            "io.open",
            "builtins.open",
        ):
            guard.setattr(operation, denied)
        render_tcp_hop(
            transport,
            entry=replace(node, id="entry"),
            leaf=node,
            leaf_params=params,
            machine_id="aaaaaaaa-0000-4000-8000-000000000057",
        )


def test_ht_6_ht_7_ht_8_listener_rules(pair):
    """HT-6 HT-7 HT-8: refusal precedes direct policy and the sole default is the selected hop."""
    from edge.direct import Destinations, DirectRoutes
    from edge.egress import Egress, TcpHopExit

    name, node, params, _, configs = pair
    policy = DirectRoutes(
        resolver="198.51.100.59", direct=Destinations.of(networks=["192.0.2.0/24"]),
        never=Destinations.of(networks=["192.0.2.7/32"]),
    )
    for outbound in (json.loads(configs[0])["outbounds"][0], {"protocol": "blackhole"}):
        rendered = profile(name).profile.render_server(
            node, profile(name).validate(params), [], egress=Egress.HOP,
            exit_via=TcpHopExit(outbound), direct=policy,
        )
        if xray_binary() is not None:
            assert validate(rendered, config_format=ConfigFormat.XRAY_JSON).ok
        config = json.loads(rendered)
        rules = [r for r in config["routing"]["rules"] if r["inboundTag"] == ["in"]]
        assert [r["outboundTag"] for r in rules] == ["refused", "hop", "direct", "hop"]
        assert config["outbounds"][0] == {**outbound, "tag": "hop"}


def test_xhttp_renders_without_the_reality_package(node, transport_fixture, monkeypatch):
    """HT-5: importing the shared renderer needs no other concrete profile."""
    import runpy
    import sys

    from edge import tcp_hop

    transport = profile("vless-xhttp")
    params = transport_fixture("vless-xhttp", "params")
    for module in list(sys.modules):
        if module.startswith("edge.transports.vless_reality."):
            monkeypatch.delitem(sys.modules, module)
    monkeypatch.setitem(sys.modules, "edge.transports.vless_reality", None)
    render = runpy.run_path(tcp_hop.__file__)["render_tcp_hop"]
    entry, _ = render(
        transport, entry=replace(node, id="entry", address="2001:db8::1"),
        leaf=replace(node, address="leaf.example.test"), leaf_params=params,
        machine_id="aaaaaaaa-0000-4000-8000-000000000057",
    )
    peer = json.loads(entry)["outbounds"][0]["settings"]["vnext"][0]
    assert peer["address"] == "leaf.example.test"
