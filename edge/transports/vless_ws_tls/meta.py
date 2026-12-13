"""What `control` may know about VLESS + WS + TLS.

Note what is NOT here compared to the first transport: no keypair. This transport
needs a random path and a client id, both of kinds ``control`` already generates —
so it cost `control` zero lines, which is the fourth criterion in one sentence.
"""

from edge.registry import (
    ConfigFormat,
    Datapath,
    KeyKind,
    KeyScope,
    KeySpec,
    Layer4,
    SubscriptionFormat,
    TransportMeta,
)
from edge.transports.vless_ws_tls import handshake

META = TransportMeta(
    name="vless-ws-tls",
    family="tcp-tls",
    # Real TLS with a real certificate, unlike Reality's borrowed handshake. The
    # node stack supplies the certificate; this transport only points at it.
    needs_tls=True,
    # The socket it binds, which is a different question from ``family`` above —
    # `control` reads this one to decide whether two transports on one node may
    # hold the same port number, and reads ``family`` for nothing at all.
    listens_on=frozenset({Layer4.TCP}),
    port_range=(443, 65535),
    # Declared explicitly rather than left to the default: a transport validated
    # by the wrong checker passes for the wrong reason.
    config_format=ConfigFormat.XRAY_JSON,
    key_material=(
        # The WebSocket path. Random, because a guessable path turns the node into
        # something an active prober can confirm: request the path, and a VLESS
        # endpoint answers differently than the camouflage site would.
        KeySpec(name="ws_path_secret", kind=KeyKind.TOKEN_32, scope=KeyScope.NODE),
        KeySpec(name="subject", kind=KeyKind.UUID4, scope=KeyScope.CLIENT),
    ),
    # A VLESS URI, same as Reality's — one format, and only that one.
    subscription_formats=frozenset({SubscriptionFormat.V1_URI_LIST}),
    # Xray again, so the same data plane as Reality's and the same consequence: the
    # connection is terminated here and a new one is opened from the address the egress
    # policy names (``egress.exit_origin``), which is what lets a node that dials a hop
    # offer this to its users at all (M25). Declared per package rather than per family:
    # what a transport does with a user's packets is its own answer.
    datapath=Datapath.RE_ORIGINATING,
    # M34: it opens every connection itself, so it can open some of them from this
    # node's own address — see ``render._direct_for_xray``.
    splits_by_destination=True,
    # What a completed handshake on this port means — M43.1, see ``handshake.py``.
    handshake=handshake.HANDSHAKE,
)
