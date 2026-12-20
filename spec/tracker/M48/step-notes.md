# M48 — step notes

## M48.1 — 2026-12-20

The public panel is opt-in. The Compose overlay mounts a directory for validated public policy. Use the same Caddy binary and environment as the deployment when generating the policy. The pinned 2.8.4 binary reads piped input from `/dev/stdin`. Its inline CA provider checks the issuer. The separate leaf verifier allows only active device identities. An empty set denies every device. The issuer, leaf and output paths must have trusted ownership and permissions. Certificate reads use the same descriptor as permission checks.

AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and three independent review rounds. Round 2 could not compare snapshots after the M44 merge moved the branch tip without changing its tree. Round 3 used the original baseline and returned CLEAN. No agents remain running for this step.

Linux `make test-infra` passed 814 tests. The isolated [smoke test](../../../tests/infra/panel-policy-smoke.sh) passed on stock Caddy 2.8.4. It exercised the default, reload, private IP access, both issuer and leaf checks, empty allowlist, selective removal and subscription delivery. The smoke used an internal server issuer. Deployment startup through the overlay, the M45 front end and device management remain for the following steps. No public ACME operation ran.

## M48.2 — 2026-12-20

Use `make panel-devices ARGS=--help`. The [operator notes](../../../deploy/caddy/panel-policy.md) describe separate private issuer and public policy directories. Prepare the disabled public policy against running M7. Enable the overlay explicitly with `PANEL_MTLS=1` and exported `HASHI_PANEL_ISSUER_DIR`, `HASHI_PANEL_POLICY_DIR` and `HASHI_PANEL_HOST`. Confirm loaded policy before issuing one identity per device. The owner transfers only the protected device export through an authenticated channel. The CA private key stays outside the mount.

The CLI serializes updates. Revocation changes only the confirmed device set. A pending journal records unfinished work. Recover online with `devices recover`. When Caddy is down, use the same opt-in publication target. The target validates policy and membership before startup, saves the new policy before accepting connections, then confirms running and mounted state. After interrupted warm recovery it still runs the requested Compose startup for every selected service.

AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and five independent review rounds. Round 5 returned CLEAN. No agents remain running for this step. Linux passed 828 infra tests. The stock Caddy lifecycle smoke and the [isolated Docker Compose smoke](../../../tests/infra/panel-device-compose-smoke.sh) passed. The latter exercised a real startup after interrupted issuance and revocation. A test double covered the additional stopped service in warm recovery.

## M48.3 — 2026-12-20

The existing M45 listener can forward the device handshake. Keep the public socket on Xray and point it at the private Caddy binding. The panel overlay adds no published ports. The [smoke](../../../tests/infra/panel-policy-smoke.sh) accepts `--shared` to exercise the production XHTTP renderer with a synthetic upstream. Each refused identity must produce a fatal certificate alert from the peer with no new upstream request. A generic reset is insufficient.

AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and two review rounds. Round 2 returned CLEAN. No agents remain running for this step. Linux passed 831 infra tests. The isolated lifecycle smoke passed directly on stock Caddy 2.8.4 and through Xray 26.11.9. M48.5 covers the full app and Compose integration.

## M48.4 — 2026-12-20

The [device guide](../../../docs/deploy/device-certificates.md) covers opt-in activation, installation, private transfer, login, revocation, recovery, rollback and the owner field checks. Check revocation with a new connection. An existing TLS connection can finish.

AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and one independent review round. The reviewer returned CLEAN. No agents remain running for this step. The guide's shell examples passed syntax checks. Linux verification passed 1,565 control, 1,312 edge, 831 infra and 275 end-to-end cases. Five static and ten MinIO cases skipped. The physical-device instructions have not been tested on the owner's Mac and iPhone.

## M48.5 — 2026-12-20

The [stand walk](../../../tests/e2e/infra/panel-device-acceptance.md) uses disposable accounts, two device identities and a real certificate-free subscription. It checks private access at both addresses before activation, after activation and after revocation. A stale hostname must fail activation while the existing identity can still change a setting. After revocation, the removed identity fails before HTTP and the remaining device works. The checks run through both direct Caddy and Xray. Service settings use separate mode-0600 files. The fixture pulls the pinned Xray image if missing. A Docker availability timeout skips setup only.

AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and four independent review rounds. Round 4 returned CLEAN. No agents remain running for this step. Linux passed 831 infra tests and both dedicated stand cases. These results cover the disposable environment. Physical device import, the owner's browser and client walk, and selective revocation on the owner's deployment remain open.
