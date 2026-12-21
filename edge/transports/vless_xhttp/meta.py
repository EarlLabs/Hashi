"""What `control` may know about VLESS + XHTTP + Reality without knowing which it is.

WHAT: this transport's ``TransportMeta`` — name, family, TLS need, legal port range
      and the key material it wants minted for it.
WHY:  the declaration keeps the charter's fourth criterion. Every kind of material
      this transport needs (an X25519 keypair, a short id, a URL-safe token, a UUID)
      is one `control` already generates, so adding it costs `control` zero lines.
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
from edge.transports.vless_xhttp import handshake

META = TransportMeta(
    name="vless-xhttp",
    preferred_new_hop=True,
    # Reality outside, HTTP/2 inside: a TLS-shaped TCP transport.
    family="tcp-tls",
    # Reality terminates TLS itself from the decoy's handshake. It must not be handed a
    # certificate of ours, and it must not sit behind a TLS proxy: it is the thing in
    # front, and what it does not authenticate it hands on to its decoy.
    needs_tls=True,
    # The socket it binds — the question `control` asks when two transports on one
    # node want the same port number. ``family`` above answers nothing.
    listens_on=frozenset({Layer4.TCP}),
    # 443 is the port this transport exists to sit on (TLS there is unremarkable), and
    # still not a default: the port is the node's placed value, chosen per node. A
    # fleet that answers on one fixed number is a fleet that can be enumerated by it.
    port_range=(443, 65535),
    # Xray, the same pinned data plane as the other VLESS transports. Declared rather
    # than left to the default: a config checked by the wrong checker passes for the
    # wrong reason.
    config_format=ConfigFormat.XRAY_JSON,
    key_material=(
        # The server's Reality private key; its public half ships to every client as
        # `pbk`, so the generator yields both and this names the public one.
        KeySpec(
            name="private_key",
            kind=KeyKind.X25519_KEYPAIR,
            scope=KeyScope.NODE,
            public_name="public_key",
        ),
        # Reality's short id. A client presenting an unknown one is handed to the
        # decoy, which is what makes a probe learn nothing. Not secret: it is in every
        # user's own URI.
        KeySpec(
            name="short_id",
            kind=KeyKind.SHORT_ID,
            scope=KeyScope.NODE,
            secret=False,
        ),
        # The XHTTP path. Random rather than chosen, so it cannot be guessed. Kept
        # encrypted at rest (the default) although every user's URI carries it: a
        # leaked database row should not hand over the one value besides the Reality
        # keys that tells this endpoint's tunnel apart from its decoy.
        KeySpec(name="xhttp_path_secret", kind=KeyKind.TOKEN_32, scope=KeyScope.NODE),
        # One VLESS client id per user, per node — client-scoped, which is what makes
        # revoking a user total: deleting this row leaves no working copy elsewhere.
        KeySpec(name="subject", kind=KeyKind.UUID4, scope=KeyScope.CLIENT),
    ),
    # A VLESS URI carries a fragment, so an appended display label survives. Only the
    # v1 list: a client that cannot read this URI cannot speak XHTTP either.
    subscription_formats=frozenset({SubscriptionFormat.V1_URI_LIST}),
    # Xray terminates a user's connection and opens its own, so the egress is the
    # address the new connection is bound to (``egress.exit_origin``) — which is what
    # lets an entry with a hop offer this to its users, failing closed when the hop is
    # down.
    datapath=Datapath.RE_ORIGINATING,
    # M34: it opens every connection itself, so it can open some of them from this
    # node's own address — see ``render._direct_for_xray``.
    splits_by_destination=True,
    # What a completed handshake on this port means — M43.1, see ``handshake.py``.
    handshake=handshake.HANDSHAKE,
)
