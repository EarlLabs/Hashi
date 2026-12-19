"""What `control` may know about VLESS + Reality without knowing it is Reality.

WHAT: this transport's ``TransportMeta`` — name, family, TLS need, legal port
      range and the key material it wants minted for it.
WHY:  the declaration is how the charter's fourth criterion is kept. `control`
      reads ``key_material`` and generates an X25519 keypair and a short id
      because the *kinds* say so, never because it recognised this protocol.
HOW:  one module-level ``META``. ``edge.registry.discover()`` imports exactly this.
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
from edge.transports.vless_reality import handshake

META = TransportMeta(
    name="vless-reality",
    # Reality is a TLS-shaped TCP transport: it borrows a real site's handshake.
    family="tcp-tls",
    # It terminates TLS itself, from the decoy's certificate chain — it must NOT
    # be given one of ours, and it must not sit behind our Caddy.
    needs_tls=True,
    # The socket it binds, which is a different question from ``family`` above —
    # `control` reads this one to decide whether two transports on one node may
    # hold the same port number, and reads ``family`` for nothing at all.
    listens_on=frozenset({Layer4.TCP}),
    # 443 is included deliberately (Reality is *supposed* to look like HTTPS) but
    # is not a default: a fleet where every node listens on 443 is still a fleet
    # you can enumerate by probing 443. The operator picks per node.
    port_range=(443, 65535),
    # Declared explicitly rather than left to the default: a transport validated
    # by the wrong checker passes for the wrong reason.
    config_format=ConfigFormat.XRAY_JSON,
    key_material=(
        # The server's Reality private key. Its public half goes into every
        # client entry as `pbk`, so the generator yields both and this declares
        # what to call the public one.
        KeySpec(
            name="private_key",
            kind=KeyKind.X25519_KEYPAIR,
            scope=KeyScope.NODE,
            public_name="public_key",
        ),
        # Reality's short id: a client that presents an unknown one is served the
        # decoy site, which is exactly the behaviour that makes probing useless.
        # Not secret — it ships to every user inside their own URI.
        KeySpec(
            name="short_id",
            kind=KeyKind.SHORT_ID,
            scope=KeyScope.NODE,
            secret=False,
        ),
        # One VLESS client id per user, per node. Client-scoped, which is what
        # makes the charter's sixth criterion (total revocation) expressible:
        # deleting this row cannot leave a working copy on another node.
        KeySpec(name="subject", kind=KeyKind.UUID4, scope=KeyScope.CLIENT),
    ),
    # A VLESS URI carries a fragment, so an externally appended display label
    # survives — this transport is deliverable in the v1 subscription format, and in
    # that one only. Declared explicitly rather than left to the default, so the day a
    # second format becomes the norm this transport's answer is a decision on the
    # record instead of whatever the default happened to be.
    subscription_formats=frozenset({SubscriptionFormat.V1_URI_LIST}),
    # Xray forwards no packet in the kernel: it accepts the user's connection and opens
    # its own, which is why ``render_server`` expresses its egress through
    # ``egress.exit_origin`` — an address the new connection is BOUND to — and not through
    # ``wg_quick_egress``. That is what makes this transport the one a node with a hop can
    # offer its users (M25, proven end to end on a real leaf), and it fails closed: with
    # the hop down the connection cannot be opened from that address at all.
    datapath=Datapath.RE_ORIGINATING,
    # M34: it opens every connection itself, so it can open some of them from this
    # node's own address — see ``render._direct_for_xray``.
    splits_by_destination=True,
    # What a completed handshake on this port means — M43.1, see ``handshake.py``.
    handshake=handshake.HANDSHAKE,
)
