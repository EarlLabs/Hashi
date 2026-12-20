# M48 — step notes

## M48.1 — 2026-12-20

The public panel is opt-in. The Compose overlay mounts a directory for validated public policy. Use the same Caddy binary and environment as the deployment when generating the policy. The pinned 2.8.4 binary reads piped input from `/dev/stdin`. Its inline CA provider checks the issuer. The separate leaf verifier allows only active device identities. An empty set denies every device. The issuer, leaf and output paths must have trusted ownership and permissions. Certificate reads use the same descriptor as permission checks.

AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and three independent review rounds. Round 2 could not compare snapshots after the M44 merge moved the branch tip without changing its tree. Round 3 used the original baseline and returned CLEAN. No agents remain running for this step.

Linux `make test-infra` passed 814 tests. The isolated [smoke test](../../../tests/infra/panel-policy-smoke.sh) passed on stock Caddy 2.8.4. It exercised the default, reload, private IP access, both issuer and leaf checks, empty allowlist, selective removal and subscription delivery. The smoke used an internal server issuer. Deployment startup through the overlay, the M45 front end and device management remain for the following steps. No public ACME operation ran.
