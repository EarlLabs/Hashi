"""VLESS over XHTTP with Reality — what this transport alone promises — M45.1.

WHAT: the properties of ``edge/transports/vless_xhttp`` that the parametrised suites
      (golden files, contract, upstream validation, the M34 split) do not single out:
      the client URI and the server agree on everything a connection depends on, the
      decoy has no default, and below the stream layer the config is the first
      transport's byte for byte.
WHY:  XHTTP is the entry's one user-facing way in after M45. A path or mode that
      differs between server and URI is a node where every handshake succeeds and
      every request lands on nothing — indistinguishable from blocking on a phone. And
      a change of transport must not move where a user exits: the hop binding, the
      resolver and the refusal of private destinations are what M3, M16 and M23 bought.
HOW:  renders through ``edge.registry.profile`` with the fixed conftest inputs, parses
      the JSON and the URI. No I/O beyond reading golden files.
"""

import json
import pathlib
from urllib.parse import parse_qs, urlsplit

import pytest
from pydantic import ValidationError

from edge.egress import Egress
from edge.registry import profile

GOLDEN = pathlib.Path(__file__).parent / "golden"

NAME = "vless-xhttp"


def render_server(node, params, credentials, **extra) -> dict:
    transport = profile(NAME)
    return json.loads(
        transport.profile.render_server(node, transport.validate(params), credentials, **extra)
    )


def client_query(node, params, credential) -> tuple[str, dict[str, str]]:
    transport = profile(NAME)
    entry = transport.profile.render_client(node, transport.validate(params), credential).entry
    parts = urlsplit(entry)
    return entry, {key: values[0] for key, values in parse_qs(parts.query).items()}


def test_the_uri_and_the_server_agree_on_path_mode_and_reality(
    node, vless_xhttp_params, vless_xhttp_credentials
) -> None:
    """Every value a connection depends on is the same on both sides."""
    server = render_server(node, vless_xhttp_params, vless_xhttp_credentials)
    stream = server["inbounds"][0]["streamSettings"]
    _, query = client_query(node, vless_xhttp_params, vless_xhttp_credentials[0])

    assert stream["network"] == query["type"] == "xhttp"
    assert stream["security"] == query["security"] == "reality"
    assert stream["xhttpSettings"]["path"] == query["path"]
    assert stream["xhttpSettings"]["mode"] == query["mode"]
    assert query["sni"] in stream["realitySettings"]["serverNames"]
    assert query["sid"] in stream["realitySettings"]["shortIds"]
    assert query["pbk"] == vless_xhttp_params["public_key"]


def test_the_uri_dials_the_node_on_its_placed_port(
    node, vless_xhttp_params, vless_xhttp_credentials
) -> None:
    """The port is the node's parameter, whatever it is — 443 is placed, not assumed."""
    moved = {**vless_xhttp_params, "port": 50443}
    entry, _ = client_query(node, moved, vless_xhttp_credentials[0])
    assert urlsplit(entry).netloc.endswith(f"@{node.address}:50443")
    server = render_server(node, moved, vless_xhttp_credentials)
    assert server["inbounds"][0]["port"] == 50443


def test_no_vision_flow_anywhere(node, vless_xhttp_params, vless_xhttp_credentials) -> None:
    """Vision is the TLS-in-TLS pattern this transport exists to avoid."""
    server = render_server(node, vless_xhttp_params, vless_xhttp_credentials)
    assert all("flow" not in client for client in server["inbounds"][0]["settings"]["clients"])
    _, query = client_query(node, vless_xhttp_params, vless_xhttp_credentials[0])
    assert "flow" not in query


def test_the_decoy_is_relayed_raw_and_told_nothing(
    node, vless_xhttp_params, vless_xhttp_credentials
) -> None:
    """dest is the node's own value, and no PROXY header names the visitor to it."""
    server = render_server(node, vless_xhttp_params, vless_xhttp_credentials)
    reality = server["inbounds"][0]["streamSettings"]["realitySettings"]
    assert reality["dest"] == "127.0.0.1:8443"
    assert reality["xver"] == 0
    assert server["log"] == {"loglevel": "warning", "dnsLog": False, "access": "none"}
    assert server["inbounds"][0]["sniffing"] == {"enabled": False}


@pytest.mark.parametrize("field", ["decoy_host", "decoy_port", "server_names"])
def test_the_decoy_has_no_default(field, vless_xhttp_params) -> None:
    """A shared default decoy makes the fleet enumerable — so there is none to share."""
    without = {key: value for key, value in vless_xhttp_params.items() if key != field}
    with pytest.raises(ValidationError):
        profile(NAME).validate(without)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("decoy_host", "https://sub.example.com"),
        ("decoy_host", "127.0.0.1:8443"),
        ("server_names", ("sub.example.com/x",)),
        ("xhttp_path_secret", "has/slash/in/it"),
        ("xhttp_path_secret", "short"),
        ("mode", "stream-sideways"),
        ("fingerprint", "netscape"),
        ("short_id", "XYZ"),
        ("port", 80),
    ],
)
def test_a_malformed_value_is_refused(field, value, vless_xhttp_params) -> None:
    with pytest.raises((ValidationError, ValueError)):
        profile(NAME).validate({**vless_xhttp_params, field: value})


def _without_stream_layer(config: dict) -> dict:
    """The config with the inbound's port, clients and streamSettings taken out."""
    inbound = {
        key: value
        for key, value in config["inbounds"][0].items()
        if key not in {"port", "settings", "streamSettings"}
    }
    return {**config, "inbounds": [inbound]}


@pytest.mark.parametrize("variant", ["server", "server-hop"])
def test_below_the_stream_layer_it_is_the_first_transport(variant) -> None:
    """Exit, resolver, refusal: a node that changes transport keeps every one of them.

    Read from the two golden files rather than re-rendered, so the comparison is against
    what each transport is already held to.
    """
    first = json.loads((GOLDEN / f"vless-reality-{variant}.json").read_text())
    this = json.loads((GOLDEN / f"{NAME}-{variant}.json").read_text())
    assert _without_stream_layer(this) == _without_stream_layer(first)


def test_under_a_hop_every_outbound_is_bound_to_it(
    node, vless_xhttp_params, vless_xhttp_credentials
) -> None:
    """M3, fail closed: with a hop there is no outbound that leaves by this node's route."""
    server = render_server(
        node,
        vless_xhttp_params,
        vless_xhttp_credentials,
        egress=Egress.HOP,
        exit_via="10.44.0.1",
    )
    assert all(out.get("sendThrough") == "10.44.0.1" for out in server["outbounds"])
