"""What a completed handshake means on this transport's port — M43.1.

WHAT: the one name a TLS handshake against this transport's port presents, and what a
      yes and a no on it establish.
WHY:  an open port in front of a dead daemon is not healthy (M22).
      A Reality node answers an unauthenticated client with its decoy's handshake, so a
      completed handshake is what shows the daemon in front of the decoy is alive.
HOW:  pure; the watch performs the handshake, this package only says under which name.
      Deliberately its own copy rather than shared with the other TLS-shaped packages:
      they agree on the shape today and nothing says they will tomorrow.
"""

from collections.abc import Mapping

from edge.registry import TlsHandshake


def server_name(params: Mapping[str, object]) -> str | None:
    """The first of the names this node accepts — the one a client sends — else its decoy."""
    names = params.get("server_names")
    if isinstance(names, (list, tuple)) and names and isinstance(names[0], str):
        return names[0]
    decoy = params.get("decoy_host")
    return decoy if isinstance(decoy, str) and decoy else None


HANDSHAKE = TlsHandshake(
    server_name=server_name,
    confirms="its port completes a TLS handshake under the name this node answers to",
    refutes=(
        "its port accepts connections but no TLS handshake completes under the name this "
        "node answers to, which is what a daemon that died behind an open port looks like"
    ),
)
