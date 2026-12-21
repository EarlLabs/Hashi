"""Full Xray profiles for explicit device imports.

WHAT: Render the same Reality connection with or without a device split.
WHY:  The proxy must remain the default even when no destination matches.
HOW:  Project the transport's URI fields before encoding. Append only inline
      routing rules and their targets to a fresh profile on opt-in.
"""

import ipaddress
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from edge.direct import Destinations, NotADestination
from edge.egress import NOT_THE_INTERNET
from edge.node import Credential, NodeView


class Variant(StrEnum):
    PLAIN = "v2box-plain"
    RULES = "v2box-rules"


@dataclass(frozen=True)
class DeviceRoutes:
    direct: Destinations
    never: Destinations

    def __post_init__(self) -> None:
        # Xray folds mapped addresses to four bytes before checking their IPv6
        # prefix. A scoped address also has no portable meaning on a device.
        # Reject the entire split, since omitting a veto could expose traffic.
        for group in (self.direct, self.never):
            for network in group.networks:
                address = ipaddress.ip_network(network).network_address
                if isinstance(address, ipaddress.IPv6Address) and (
                    address.ipv4_mapped is not None or address.scope_id is not None
                ):
                    raise NotADestination("unsupported IPv6 network for device routing")

    def routing(self) -> dict:
        # Xray ANDs different conditions within a rule. Keep IP and name
        # matches separate, resolving names early enough for network vetoes.
        rules = [{"type": "field", "ip": list(NOT_THE_INTERNET), "outboundTag": "refused"}]
        for tag, group in (("proxy", self.never), ("direct", self.direct)):
            domains = [f"domain:{suffix}" for suffix in group.suffixes]
            domains.extend(f"full:{name}" for name in group.names)
            if domains:
                rules.append({"type": "field", "domain": domains, "outboundTag": tag})
            if group.networks:
                rules.append({"type": "field", "ip": list(group.networks), "outboundTag": tag})
        rules.append({"type": "field", "network": "tcp,udp", "outboundTag": "proxy"})
        return {"domainStrategy": "IPOnDemand", "rules": rules}


def reality_profile(
    node: NodeView,
    port: int,
    credential: Credential,
    fields: Mapping[str, str],
) -> dict:
    user = {"id": credential.subject, "encryption": fields["encryption"]}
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

    peer = {"address": node.address.strip("[]"), "port": port, "users": [user]}
    proxy = {
        "tag": "proxy",
        "protocol": "vless",
        "settings": {"vnext": [peer]},
        "streamSettings": stream,
    }
    label = " · ".join(dict.fromkeys(filter(None, (node.location_label, node.display_name))))
    config = {
        "remarks": f"{label} · {fields['type']} {port}",
        "log": {"access": "none", "error": "none", "dnsLog": False, "loglevel": "none"},
        "inbounds": [],
        "outbounds": [proxy],
    }
    return config


def with_routes(profile: dict, routes: DeviceRoutes) -> dict:
    """Keep the original plain profile intact for separate delivery."""
    if routes.direct.empty:
        return profile
    return {
        **profile,
        "routing": routes.routing(),
        "outbounds": [
            *profile["outbounds"],
            {"tag": "refused", "protocol": "blackhole"},
            {"tag": "direct", "protocol": "freedom"},
        ],
    }
