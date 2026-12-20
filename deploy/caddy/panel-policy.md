The default stack uses the image Caddyfile. Public panel access requires the
panel-mtls Compose overlay and a separate lowercase DNS name pointing at Caddy.
The enabled TLS app disables session tickets for every hostname. Subscription
clients perform a full handshake, with extra CPU and latency, without sending
a device certificate. Existing connections may finish after a reload.

Generate a fresh candidate with the same pinned Caddy binary and environment
as the target, including its public issuer setting. The optional final
`--caddy` argument accepts a command prefix ending in the target caddy binary
(for example, append `--caddy docker compose exec -T caddy caddy` with the
target Compose project selected). Adapt and validate read the piped candidate
from `/dev/stdin` inside that process. The renderer reads
the M7 Caddyfile next to it. Regenerate after changing its deployment inputs.
Supply one public PEM per file, from a trusted owner-controlled directory.
Omit all leaf options for zero active devices.

    python3 deploy/caddy/panel_policy.py panel.example.test issuer.pem candidate.json --leaf device.pem

For initial activation, place the validated candidate at
`$HASHI_PANEL_POLICY_DIR/current.json` before selecting the overlay. Use a
dedicated owner-controlled directory on the daemon host containing only public
JSON policy. Keep issuer and device keys outside it. M48.2 should serialize
updates, validate each new candidate, reload it through Caddy's container-local
admin endpoint, verify the loaded configuration, then atomically replace
current.json for future starts. Treat failure or interruption as unconfirmed
and reconcile the running and persisted policies before reporting success.

From the repo root on isolated Linux, with stock Caddy v2.8.4, Python 3,
OpenSSL, curl and iproute2 available, run

    unshare --user --map-root-user --net bash tests/infra/panel-policy-smoke.sh

This uses temporary certificates, loopback and an internal server issuer.

M48.2 must keep certificate inputs and candidate outputs under directories
owned by root or the rendering user, without group or other write permission.
Use physical paths without symlinks or parent traversal. A private directory
created with mktemp under the system sticky temporary root is supported.
Create each candidate under a fresh filename. Publication uses a same-directory
hard link after the write closes, so the filesystem must support hard links.
