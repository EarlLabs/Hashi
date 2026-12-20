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

### Issuer host operations

Use a local Docker daemon and a single operator account. Create two empty
directories outside the checkout with mode 0700, on a local filesystem. Keep
the issuer directory outside every container mount, backup and build context.
Use the same issuer directory for every operation on this panel. Reserve the
policy directory for this issuer. Set HASHI_PANEL_POLICY_DIR to its absolute
path for Compose. The Caddy container must be able to read owner-only policy.
From the checkout, the CLI or Make wrapper accepts the same arguments:

    make panel-devices ARGS="--help"
    devices() { python3 deploy/caddy/panel_devices.py --state "$ISSUER" --policy "$HASHI_PANEL_POLICY_DIR" --hostname "$PANEL_HOST" "$@"; }

With the existing M7 Caddy running, use `devices prepare`. This checks the
running base config and prepares an empty allowlist without loading it.
Start Caddy with the additional overlay using your existing publication target
(`make up-panel PANEL_MTLS=1` or `make up-panel-over-ssh PANEL_MTLS=1`).
Retain this flag on subsequent starts. Run `devices status` before issuing.
For an isolated Compose project select its project via COMPOSE_PROJECT_NAME,
pass its synthetic --env-file and repeat -f for its Compose files before the
subcommand. Prepare through the base container before adding the overlay.

Use `devices issue phone`, then transfer only
`$ISSUER/device-phone/identity.p12` through the authenticated tunnel or SSH.
Supply the password separately. Automation can pipe one password line directly
from a private source to `issue phone --password-stdin`. Use `devices list`
for registry membership, `devices revoke phone` for selective removal and
`devices status` for live confirmation. Names are permanent. Established
connections may finish. Revoking the final name restores the empty allowlist.

After an interrupted update, fix the reported prerequisite (including disk
space, permissions, mount and admin availability), then run `devices recover`.
Recovery rolls the journal forward and checks the container's saved and live
JSON. If no journal was written, check list and status before retrying. An
inactive export left by failed issuance must stay on the host; issue a fresh
name. For unexpected policy drift investigate the Compose project, mount and
external edits before restoring the last known registry policy. For interrupted
initial preparation before first activation, leave M7 running, quarantine the
two unused directories privately and prepare again with fresh directories.
If initial overlay startup fails, rerun the original M7 publication target
without PANEL_MTLS and check private access and subscription delivery.

For either publication target with PANEL_MTLS=1, export HASHI_PANEL_ISSUER_DIR
(the CLI's --state), HASHI_PANEL_HOST (--hostname), and HASHI_PANEL_POLICY_DIR
(--policy) in the invoking shell. Keep M7 running during first activation.
The Make target holds the issuer and policy locks through startup. It checks
the registry against a fresh render in one-off Caddy containers using the
selected Compose files and checks the target mount before starting services.
Only the public policy directory is added to the Caddy mounts. For a pending transaction with Caddy running, use `devices recover`.
If Caddy is down, use the original publication target with `PANEL_MTLS=1`.
It verifies the journal against the registry and selected deployment, saves
the intended membership before starting Caddy, and clears the journal only
after confirming the running and persisted policy. Retry the same target
after an interrupted cold recovery. Device membership updates
preserve the confirmed deployment configuration across checkout changes.

With a prepared registry, either opt-in publication target can start Caddy
after a Compose down. Running Caddy must match M7 or the saved overlay.
A failed project lookup or ambiguous Caddy state stops activation.

On a disposable Linux Docker daemon with caddy:2.8.4-alpine already loaded,
run the following from the checkout to exercise running M7, an existing
overlay, and a cold start through the activation CLI. The fixture uses an
internal network, an internal server issuer, and no published ports.

    DISPOSABLE_PANEL_DAEMON=yes bash tests/infra/panel-device-compose-smoke.sh

On an M45 entry, retain the existing HASHI_PUBLIC_TLS_PUBLISH loopback
mapping when enabling the overlay. Xray retains the public socket and uses
the existing Caddy mapping as its Reality target for ordinary TLS. The
panel hostname must resolve to that entry. The overlay adds no port mapping.

For MT-9, run from the checkout on disposable Linux with the project Python
environment active, stock Caddy 2.8.4 and Xray 26.11.9 on PATH. The shared
listener uses namespace port 10443 and forwards to Caddy on 443. The private
listener probes still connect directly.

    unshare --user --map-root-user --net bash tests/infra/panel-policy-smoke.sh --shared
