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
