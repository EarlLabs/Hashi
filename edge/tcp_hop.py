"""Paired Xray configs for a single selected TCP hop."""

import json
import re
from collections.abc import Mapping

from edge.egress import NOT_THE_INTERNET
from edge.endpoints import is_bare_endpoint
from edge.node import NodeView
from edge.registry import Transport
from edge.relay import HopNotRenderable


def valid_machine_id(value: object) -> bool:
    """Use the same hyphenated UUID form for admission and rendering."""
    return isinstance(value, str) and re.fullmatch(
        r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", value
    ) is not None


def render_tcp_hop(
    transport: Transport,
    *,
    entry: NodeView,
    leaf: NodeView,
    leaf_params: Mapping[str, object],
    machine_id: str,
) -> tuple[str, str]:
    """Pass the resolved transport, selected leaf's placed params and hop UUID.

    Returns the entry outbound config and the dedicated leaf listener config.
    The entry originates the connection and needs no listening port.
    """
    if entry.id == leaf.id:
        raise HopNotRenderable("a node cannot be its own exit")
    if not all(is_bare_endpoint(node.address) for node in (entry, leaf)):
        raise HopNotRenderable("each TCP hop endpoint needs a bare address")
    if not valid_machine_id(machine_id):
        raise HopNotRenderable("a TCP hop requires a machine UUID")
    settings = getattr(transport.profile, "tcp_hop_settings", None)
    if settings is None:
        raise HopNotRenderable("unsupported TCP hop transport")
    params = transport.params_model.model_validate(leaf_params)
    stream, identity = settings(params, machine_id)

    stream["security"] = "reality"
    outbound = {
        "protocol": "vless",
        "settings": {
            "vnext": [
                {
                    "address": leaf.address,
                    "port": params.port,
                    "users": [{**identity, "encryption": "none"}],
                }
            ]
        },
        "streamSettings": {
            **stream,
            "realitySettings": {
                "serverName": params.server_names[0],
                "fingerprint": params.fingerprint,
                "shortId": params.short_id,
                "publicKey": params.public_key,
            },
        },
    }
    inbound = {
        "tag": "in",
        "protocol": "vless",
        "port": params.port,
        "settings": {"decryption": "none", "clients": [identity]},
        "streamSettings": {
            **stream,
            "realitySettings": {
                "dest": f"{params.decoy_host}:{params.decoy_port}",
                "serverNames": params.server_names,
                "privateKey": params.private_key,
                "shortIds": [params.short_id],
            },
        },
    }
    log = {"loglevel": "warning", "access": "none", "dnsLog": False}
    return (
        json.dumps({"log": log, "outbounds": [outbound]}),
        json.dumps(
            {
                "log": log,
                "inbounds": [inbound],
                "routing": {
                    "domainStrategy": "IpOnDemand",
                    "rules": [
                        {
                            "type": "field",
                            "inboundTag": ["in"],
                            "ip": NOT_THE_INTERNET,
                            "outboundTag": "refused",
                        },
                        {"type": "field", "inboundTag": ["in"], "outboundTag": "direct"},
                    ],
                },
                "outbounds": [
                    {"tag": "direct", "protocol": "freedom"},
                    {
                        "tag": "refused",
                        "protocol": "blackhole",
                        "settings": {"response": {"type": "none"}},
                    },
                ],
            }
        ),
    )
