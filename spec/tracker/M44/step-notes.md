# M44 — step notes

## M44.1 — 2026-12-20

Integrated the direct-ownership work from `30fff9b` in the current branch. Migration 0017 follows 0016 and keeps existing nodes public. The ownership selector, link grants and subscription publication use the selected active user. Ownership remains assigned after revocation and nobody receives that private node until the operator changes the selection.

- Changes that can write a node before granting credentials must take the grant population lock first. Concurrent link issuance and serving changes have two-session PostgreSQL regressions.
- Record the SSH host key before reconnecting. Withdraw old per-host subscription files before committing a restriction and publish from committed credentials afterwards. The recovery marker covers interrupted removal or publication. Confirm that the restarted delivery listener has bound its port. Public applies without ownership changes or withdrawals retain the previous unmeasured result for unavailable readings.
- Keep the affected link and node identifiers until confirmed full apply. User and link revocations must include these hosts even when the credentials have already disappeared from current grants. This records configuration work only.
- Eligibility determines both granted transports and the denominator for user coverage. The panel and bot distinguish a fleet with no serving nodes from a user with no eligible routes. Two smaller follow-ups are in the carry-over list.
- AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and fourteen independent review rounds. Round 14 returned zero critical and zero high issues. No agents remain running for this step. The focused run passed 145 tests. The final Linux `make verify` exited 0 with 1,552 control, 1,308 edge, 773 infra and 272 end-to-end passes. Five static checks and ten MinIO cases skipped. The standalone health scenario ran after the regular suite.

## M44.2 — 2026-12-20

AI Kit used the same Codex CLI model for the implementer and two review rounds. Round 2 confirmed that WireGuard and AmneziaWG place the unreachable default and source rule in PreUp before the source address can bind. PostUp enables the live route. PostDown leaves the guard in place. The reviewer returned CLEAN. No agents remain running for this step. Linux passed 1,312 edge tests with three upstream AmneziaWG checks skipped. Live traffic testing belongs to M44.5.

Use `edge.relay.hop_routes(entries, shared=shared_id)` once per entry with near-side HopEnd values keyed by hop ID. Pass the selected table to `render_hop` as `route_table`. Use `render_bound_server(..., hop=hop_id, routes=routes, direct=...)` for a bound transport. Missing bindings raise HopNotRenderable. Ordinary single-hop rendering retains its defaults.

## M44.3 — 2026-12-20

Migration 0018 adds dedicated bindings. For a private exit use `POST /api/hops` with `dedicated: true`, an entry, a private leaf and a tunnel transport. Specify `template_id` if several entry listeners are eligible. `listener_port` is optional. The ordinary request stays shared and refuses private far ends. A dedicated entry must stay public. `NodeTransport.bound_hop_id` refers to its near end. `relay.eligible_far_node()` distinguishes an unavailable route from a public far node. The display name is `<far node> via <entry node>`. The client dials the entry's placed port.

Ownership, grants and removal serialize before locking nodes. A publication failure retains the hop IDs for retry. Removing a surviving half returns its own node ID. Missing or disabled peer bindings withhold only the affected route. Health checks use the bound peer for dedicated listeners and ignore disabled shared hops.

AI Kit used the same CLI model for the implementer and four independent review rounds. Round 4 returned CLEAN after confirming the dedicated and ordinary health checks, shared entry protection, removal contention, retry and both half-hop cases. No agents remain running for this step. Linux passed 55 focused tests and 1,562 control checks with two WireGuard skips.

## M44.4 — 2026-12-20

Nodes shows each private route and its apply state. A dedicated route becomes available after the listener and both hop ends have applied. Subscriber visibility requires a serving far node. Pending grants survive a temporary withdrawal. Reassigning or publishing the leaf preserves the dedicated binding and the ordinary entry exit. Incomplete hop dialogs name the surviving hosts and any listener that will be removed.

Keep ownership labels independent of subscription decryption. Read the nickname and revocation time directly. Show pending delivery on the affected host even after a partial withdrawal left the node public. Saving the current assignment again retries delivery. The panel regressions cover the ownership POST, reloading Nodes, refreshing subscriptions for both users and checking the shared exit.

AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and six independent review rounds. Round 6 returned CLEAN. No agents remain running for this step. Linux passed 41 focused tests and 1,564 control tests with two WireGuard skips.

## M44.5 — 2026-12-20

The private stand uses three isolated nodes, an isolated device and an exit observer. The control plane applies via synthetic SSH and SFTP. Xray and AmneziaWG carry real traffic within the stand. Each node has separate job storage. The merged Compose model must pass the mount check before startup. See `.e2e/private-stand.md` for prewarming and the browser walk. The dedicated command is `make e2e-private-nodes` and runs at the end of `make e2e-verify`.

Use `subscription_document` for anonymous refresh from the originally issued link. Check publication and restriction before apply. After apply, try every previously working configuration for each non-owner link against both paths. The stand uses the bound listener's assigned port and the hop's interface name. The outage phase checks shared traffic, private denial and unchanged audit state. Apply again to prove recovery. Internal diagnostics expose only fixed categories.

AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and five independent review rounds. Round 5 returned CLEAN. No agents remain running for this step. Linux `make verify` passed 1,564 control, 1,312 edge, 791 infra, 273 regular end-to-end and two isolated scenarios. Five static checks and ten MinIO cases skipped. The two empty-stand scenarios skipped in the regular suite and passed separately. The early observer syntax failure and the Compose loader failure were fixed before this run.

## M44.6 — 2026-12-20

Integrated the XHTTP selector from PR #24 and preserved the owner's test naming and example. The Mac setup installs a runner with `list`, `connect` and `check-all`. Selection uses route metadata from the refreshed link. The existing display label survives. A usable older VLESS link can still carry traffic and reports an unknown path where delivery omitted that information. The runner refuses to guess that path.

Use `bash ~/hashi-vpn.sh --help` for the installed commands. Connect starts a foreground loopback SOCKS proxy on the selected port and verifies that the launched Xray owns the listener. Check-all takes an observer URL and reports each observed exit, continuing after a failure. The stand checks the winner of concurrent starts and a healthy route after a failed one. The installed command parser and renderer were tested under macOS Bash 3.2. Live Xray clients ran on the isolated Linux device with a synthetic subscription. No system tunnel or owner device was changed.

AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and three independent review rounds. Round 3 returned CLEAN. No agents remain running for this step. Linux `make verify` passed 1,565 control, 1,312 edge, 800 infra, 273 regular end-to-end and two isolated scenarios. Five static checks and ten MinIO cases skipped. An earlier run timed out at the second bot startup in HW-30. Its isolated rerun and two complete runs passed with the original timeout.
