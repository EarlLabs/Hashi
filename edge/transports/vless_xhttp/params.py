"""Every knob this transport exposes, validated where it is owned.

WHAT: the Pydantic model for VLESS + XHTTP + Reality node parameters, and
      ``xhttp_path``, the one place the path is derived from its secret.
WHY:  validation lives beside the template that consumes the values, so a rule and
      its use cannot drift apart, and it is the last line before operator text reaches
      a config file: a decoy with a quote in it, or a port outside the declared range,
      is refused here rather than producing a config the daemon refuses on the node.
HOW:  ``Params`` is loaded by ``edge.registry.profile()`` and applied by
      ``Transport.validate()``. Nothing outside this package constructs it.

The Reality half repeats the rules of ``edge/transports/vless_reality/params.py``
rather than importing them, on purpose: a transport imports no other transport, so
retiring that one can never break this one.
"""

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

from edge.transports.vless_xhttp.meta import META

# A hostname or a dotted IPv4 address, conservatively. The job is to refuse anything
# that could change the meaning of the JSON it is interpolated into (quotes, braces,
# whitespace) and the shapes that are simply mistakes (a URL, a host:port pair).
HOSTNAME = re.compile(r"^(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?"
                      r"(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$")

# Reality short ids are hex; Xray accepts 0–8 bytes.
SHORT_ID = re.compile(r"^[0-9a-f]{2,16}$")

# A path segment safe in both a JSON config and a URI query value. The minted token is
# 43 URL-safe characters; the bounds leave room for an operator-typed replacement.
PATH_SECRET = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

# Xray's uTLS fingerprint names. A closed set because a typo does not fail loudly: the
# client falls back and its handshake silently stops imitating the browser it named.
FINGERPRINTS = frozenset({"chrome", "firefox", "safari", "ios", "android", "edge", "random"})

# XHTTP's upload modes, as Xray spells them. Closed for the fingerprint's reason: an
# unknown mode is not refused by every client, and a client that guesses differently
# from the server connects and carries nothing.
MODES = frozenset({"auto", "packet-up", "stream-up", "stream-one"})


def xhttp_path(secret: str) -> str:
    """The full XHTTP path, derived from the secret in exactly one place.

    A function rather than only a model property because rendering receives validated
    parameters as a plain mapping, and the server template and the client URI must not
    derive the path each their own way: a mismatch is a node where every handshake
    succeeds and every request then lands on nothing, which reads like blocking.
    """
    return f"/{secret}"


class Params(BaseModel):
    """VLESS + XHTTP + Reality parameters for one node."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    # The range is interpolated from the declaration the validator enforces, so the
    # hint an operator reads under this box cannot drift from it.
    port: int = Field(
        description=(
            f"the port Xray listens on — {META.port_range[0]} to {META.port_range[1]}. "
            "XHTTP is meant for the port where TLS is unremarkable; whichever you pick, "
            "nothing else on this host may hold it."
        )
    )

    # Where an unauthenticated connection is handed: the TLS server whose handshake this
    # node borrows. NO DEFAULT, for the reason the charter gives against a shared decoy.
    # It may be an address on this host — the node's own web server behind it, which is
    # the one decoy whose name and address agree — and the port is required for the
    # same reason: that server cannot be on the port this transport holds.
    decoy_host: str = Field(
        description=(
            "the TLS server that answers everything that is not a client; "
            "never a project default"
        )
    )
    decoy_port: int = Field(
        ge=1, le=65535, description="the port that server answers TLS on"
    )

    # The SNI values accepted. Names the decoy actually serves, or the borrowed
    # handshake does not verify; the first one is what every client sends.
    server_names: tuple[str, ...] = Field(min_length=1)

    # Node-scoped material, minted by `control` from META.key_material.
    private_key: str = Field(min_length=1, repr=False)
    public_key: str = Field(min_length=1)
    short_id: str
    xhttp_path_secret: str = Field(repr=False)

    fingerprint: str = "chrome"
    mode: str = "auto"

    @field_validator("port")
    @classmethod
    def _port_in_declared_range(cls, value: int) -> int:
        """The range is declared once, in META — not repeated as a literal here."""
        return META.clamp_port(value)

    @field_validator("decoy_host")
    @classmethod
    def _decoy_is_a_hostname(cls, value: str) -> str:
        if not HOSTNAME.match(value):
            raise ValueError(
                f"decoy_host {value!r} is not a bare hostname or address — "
                "no scheme, no port, no path"
            )
        return value

    @field_validator("server_names")
    @classmethod
    def _server_names_are_hostnames(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for name in value:
            if not HOSTNAME.match(name):
                raise ValueError(f"server name {name!r} is not a bare hostname")
        return value

    @field_validator("short_id")
    @classmethod
    def _short_id_is_hex(cls, value: str) -> str:
        if not SHORT_ID.match(value):
            raise ValueError(f"short_id {value!r} must be 2-16 lowercase hex characters")
        return value

    @field_validator("xhttp_path_secret")
    @classmethod
    def _path_is_url_safe(cls, value: str) -> str:
        if not PATH_SECRET.match(value):
            raise ValueError("xhttp_path_secret must be 8-64 URL-safe characters")
        return value

    @field_validator("fingerprint")
    @classmethod
    def _fingerprint_is_known(cls, value: str) -> str:
        if value not in FINGERPRINTS:
            raise ValueError(
                f"fingerprint {value!r} is not one Xray knows: {sorted(FINGERPRINTS)}"
            )
        return value

    @field_validator("mode")
    @classmethod
    def _mode_is_known(cls, value: str) -> str:
        if value not in MODES:
            raise ValueError(f"mode {value!r} is not an XHTTP mode: {sorted(MODES)}")
        return value

    @property
    def xhttp_path(self) -> str:
        """This node's XHTTP path. Delegates, so there is one derivation."""
        return xhttp_path(self.xhttp_path_secret)
