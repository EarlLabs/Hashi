# M48 — spec deviations

## M48.1

Enabled mode turns off TLS session tickets for the Caddy instance. The pinned [Caddy policy](https://github.com/caddyserver/caddy/blob/v2.8.4/modules/caddytls/connpolicy.go) applies this setting across its TLS app. The [Go TLS configuration](https://pkg.go.dev/crypto/tls#Config) documents when client verification callbacks run. Requiring a fresh handshake ensures the device policy runs on new connections after revocation. Existing connections can finish.

This implementation decision under delegated execution adds a full handshake for subscription connections on that instance. Their content, authorization and certificate-free access remain unchanged. The default private-only deployment retains its existing TLS policy. Record this tradeoff in the operator guide and final spec sync.

## M48.2

No additional deviations. The public panel stays disabled until explicit activation.

## M48.3

No deviations. The existing handoff preserves client authentication. The tests exercise it with an internal server issuer.

## M48.4

No deviations. The owner guide explicitly separates the live field check.

## M48.5

No deviations. The stand uses two loopback addresses for the two private authorities.
