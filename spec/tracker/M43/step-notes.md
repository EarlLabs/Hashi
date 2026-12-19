# M43 — step notes
Conventions established here. They bind later steps, and later milestones in
this codebase, until something supersedes them. Follow them; do not relitigate.

Models: implementer sonnet (middle tier), reviewer `reviewer-strict` on opus (top tier).

## M43.1 — the checks, run once, as data
- **Calling a pass:** `health_checks.run_fleet_checks(session, settings=apply.settings(), prober=prober.from_settings(settings), now=..., previous_hops={node_id: report.hop})`. `from_settings` returns `None` when no prober URL is set. Pass each node's previous `NodeReport.hop` back in, or the "bytes moving" half of the hop check cannot judge.
- **Results** are `CheckResult(node_id, check, level, outcome, reason, transport)`. Checks are PORT, HANDSHAKE, TUNNEL, HOP and SSH. Outcomes are PASS, FAIL or UNKNOWN; `Reason` is a closed enum, so no free text, address or credential is ever in a result (HW-22).
- **UNKNOWN means "could not ask"**, never a failure (HW-9). It must not count toward the down or the up streak. `NodeReport.failing()` returns FAIL results only.
- **Levels:** PORT, HANDSHAKE and SSH are PLAIN; TUNNEL and HOP are INSIDE. Alert wording switches on `result.level` (INSIDE: "inside the protocol"; PLAIN: "at the address") and on `Check`.
- **HW-27's "apply this node" text** keys off `Reason.NOT_PLACED` on the TUNNEL check. (That reason also covers the rare "no address for the watch" case; see carry-over.)
- **Only ACTIVE and DEGRADED nodes are watched** (`WATCHED`, HW-10).
- **The probe credential** is the `probe_credentials` table (migration 0014). Only apply and rotation touch it, through `probe_credentials.ensure_for_node`, `rendered_for` and `discard`. Anything that re-renders a node goes through `render_for_node` and gets the credential automatically.
- **WireGuard-family probe address:** just past the user pool, derived on every render and never stored.
- **Peer-count assertions:** any test that counts peers or clients in a pushed config after an apply must allow one extra, the watch's. The pattern is `sorted(r for r in after if r != watch) == before`.
- **Prober contract:** `POST {prober_url}/tunnel` with `{format, content, fetch_url}` returns `{fetched, exit_address}`. A 503 means the prober could not try (UNKNOWN). `fetched:false` means the tunnel was up and the fetch through it failed. One node's tunnels are asked one after another, behind a per-pass lock.
- **A new transport** declares `handshake=` and/or `hop_question=` in its own `meta.py` (edge/registry.py was widened to allow this; see docs/decisions.md). Its in-tunnel client goes in the prober image.
- **Test harness:** `tests/control/test_a_nodes_health_is_checked_from_outside.py` has `FakeNetwork` (it monkeypatches `health_checks.reach.*` and `NodeConnection`), `FakeProber`, `a_node`, `with_a_hop` and `place_probe_credential`. The `accepting_nodes` fixture lets an apply complete without a host. Call `session.expire_all()` before re-reading state.
- **Comments:** three review rounds went on comments that described another module. Write what THIS code does or requires, and why. Name the other side by path and stop. Never claim alerting or paging that does not exist yet.
- **Local testing:** control tests need Postgres on 127.0.0.1:54132. Run the zone verifies one at a time, since a parallel run on the shared database makes false failures.

## M43.2 — schedule and state (round 1 resumed on 2026-12-19, repairs awaiting review)
- The loop is `health_watch.watch_forever`, started in the lifespan. It sleeps, then runs a pass. Settings: `health_watch_interval` (default 60; 0 turns it off), `health_down_threshold` (default 3) and `health_up_threshold` (default 2). The old `services/health.py` re-measure loop is kept.
- Passes run per node, each in its own session, through `run_node_checks`. A node whose checks raise does not lose the rest of the fleet's pass.
- Migration 0015 adds three tables. `node_health` holds status, streaks, `checked_at`, `changed_at` and the hop reading. `node_health_results` holds the last pass, one row per check. `health_alerts` holds `kind` down/up, `delivered_at`, `attempts` and `last_attempt_at`.
- For M43.3: `health_watch.pending_alerts(session)` returns undelivered alerts, oldest first. Say what is true NOW, from `NodeHealth` and `NodeHealthResult`; send one message per node and mark all its pending rows delivered.
- For M43.4: no `NodeHealth` row means "not yet checked". "Not delivered" means `delivered_at` is null and `attempts > 0`. The "apply this node" text keys off `check == "tunnel"` with `reason == "probe-credential-not-placed"`.
- For M43.5: the watch is on by default, so pin `HASHI_HEALTH_WATCH_INTERVAL` on the stand.

### 2026-12-19 — round 1 of 3

The owner interrupted the first attempt on 2026-12-14. AI Kit 0.8.0 resumed in Codex local mode. The reviewer and repair implementer used the CLI model `gpt-6.2-astra` because the project has no Codex tier mapping. The reviewer examined `6d75c9f..2a19d4e` and reported 0 Critical and 4 High. No agents remain running.

- Three code findings received local repairs. Both thresholds now require at least two results. Each node gets its own check start time for handshake freshness and persisted timestamps. The module header now describes only this watch. No spec deviations or disagreements.
- The configuration regression uses two failures for down and three successes for recovery. The timing regression advances a fixture clock six minutes after the first check and checks the second node's stale handshake and timestamps without sleeping.
- Verification remains open. The orchestrator ran the four Make targets separately under Linux because the reviewer lacked Docker and Postgres access and native macOS failed on Linux loopback bindings. Control passed 1,491 with two skips, edge passed 1,308 with three skips and infra passed 731. The disposable Linux end-to-end run passed 266 and skipped ten MinIO cases because the image was unavailable. Three VLESS WebSocket lookup cases failed on both hosts.
- The fixture in `tests/e2e/edge/test_a_user_exits_at_the_leaf_and_not_at_the_entry.py` is unchanged from main. Its client sets `allowInsecure` at line 1076. Xray 26.11.9 rejects that setting in a standalone config check. Resolve the baseline fixture before round 2. Keep the approved diagrams frozen. The local reports and logs are under `.acceptance/M43/`.

### Baseline fixture repair — 2026-12-19

The owner approved a separate repair of the existing VLESS WebSocket test. Both lookup proxies present the same disposable certificate from `lookup_certificate`, and the test client pins its SHA-256 fingerprint. The five live lookup cases passed. Review round 1 flagged a missing privilege prerequisite for `wg-quick strip` in the test image. Round 2 confirmed the Linux edge rerun (1,308 passed, three AmneziaWG skips) and returned CLEAN. The implementer and both reviewers used the same Codex CLI model as M43.2. No agents remain running for this repair.

### Owner pause — 2026-12-19, 13:24 MSK

M43.2 review round 2 of 3 was interrupted before a verdict. The Linux `make verify` run passed control (1,491, two skipped), edge (1,308, three skipped) and infra (731). The owner paused during end-to-end testing. The reviewer and disposable engine stopped. Resume with full verification and round 2 using a fresh reviewer. Local evidence is in `.acceptance/M43/` (verify2.log, review2-2.txt, resume.json). Keep the fixture repair separate from the M43.2 diff. M43.3–5 remain open.

### M43.2 — resumed 2026-12-19, round 2 CLEAN

The fresh reviewer verified all four findings. Linux control passed 1,491 with two skips, edge 1,308 with three skips, infra 731 and end-to-end 269 with ten MinIO skips. The read-only reviewer checked the orchestrator's logs, lint and seven database-free checks. No outstanding findings or new deviations. No agents remain running for this step. Subsequent steps use AI Kit 0.8.0 in local mode with CLI model `gpt-6.2-astra` for both roles unless specified.

## M43.3 — Telegram delivery, 2026-12-19, stopped at the three-round cap

The AI Kit implementer and three fresh reviewers used the configured Codex CLI model in local mode. No agents remain running. Review round 3 verified every delivery finding. The step stays open because one High verification finding remains. No Medium or Low findings were filed in these rounds.

- The bot holds the only bot token. Alert delivery runs independently of login and polling. Configure a second route through the `telegram-alert-egress` profile as described in `deploy/egress/README.md`. A live operator-supplied route has not been tested.
- Migration 0016 stores the original check and level. Initial deliveries preserve each transition in order and commit separately. After a failed delivery the retry uses the latest state. For M43.4 keep the pending-attempt distinction from M43.2.
- For M43.5 the disposable stand includes a second leaf with a fixed relay restricted to fake Telegram. `/_test/secondary-sent` proves which leaf delivered the message. The HW-30 case starts the bot during a primary outage and verifies one message, the database marker and no duplicate on restart. The five focused checks passed. An earlier AmneziaWG setup error in the existing edge suite cleared on rerun.
- Final static checks passed 3,548 with five skips. Both full end-to-end runs passed 270, skipped ten MinIO checks, and failed only `tests/e2e/infra/test_restore_proves_the_backup.py:1519`. After the simulated four-day gap the scheduler returned zero but the test still counted two archives, expecting three. Both runs completed teardown. The cause is unconfirmed. Compare the actual record after catch-up and artifact timestamps before concluding the scheduler skipped a run.
- Resume after owner authorizes further review. Local evidence under `.acceptance/M43/` includes `before3.json`, `review3-3/report.txt`, `failover3f.log`, `g33f-static.log`, `g33f-stand.log` and `g33retry.log`. M43.4 and M43.5 remain open.

### M43.3 — owner-approved extra round 4 CLEAN, 2026-12-19

A separate infra repair reproduced two successful automatic dumps overwriting one archive in the same second. The writer now publishes by hard link and retries a timestamp collision without overwriting the first payload. Explicit destinations retain their old behavior. Independent review passed in one round, including a deterministic regression. M43.3 round 4 verified every previous finding and the original backup catch-up scenario. Static checks passed 3,549 with five skips. End-to-end passed 271 with ten unavailable MinIO cases skipped. No outstanding findings or changes to the frozen scenarios. No agents remain running for either step.

## M43.4 — panel health, 2026-12-19, third-round repair awaiting independent review

AI Kit ran the held implementer and three independent reviewers in local mode using the configured Codex CLI model. No agents remain running. No Medium or Low findings were filed. The step remains open at the three-round cap.

- W-5 adds bulk-loaded per-node state, UTC check time, current failures and levels, delivery status and the apply prompt to the Nodes page and table refresh.
- Round 1 flagged the delivery label and missing literal test IDs. Round 2 confirmed traceability and identified a configured bot yet to connect as a separate case. The solution uses a non-secret configuration boolean instead of inferring configuration from a database connection. A configured sender awaiting its first attempt shows “alert awaiting delivery”. No configured sender or a failed attempt shows “alert not delivered”. A later queued transition does not clear a failure.
- Round 3 confirmed the startup case and flagged a later profile-less deployment resetting the flag while the bot stays running. The repair preserves the configured state across the four deployment targets, including the later profile-less run. A separate disposable Compose lifecycle check passed using isolated fixture services, including explicit bot stop and a missing credential. No real deployment was changed.
- Post-repair Linux results were 1,507 control, 1,308 edge, 744 infra and 271 end-to-end passes. Two control and three AmneziaWG checks skipped, as did ten MinIO cases. All seven panel health tests also passed separately. The final change still needs independent review. Evidence is under `.acceptance/M43/` in `before4.json`, `review4-3/report.txt`, `fix4-3/report.txt`, `proof4.log`, `panel4proof.log`, `g43post-static.log` and `g43post-stand.log`.
- Next work after review is M43.5 and the frozen-spec sync and acceptance. The separate M44 worktree at commit `30fff9b` uses migration number 0014, now occupied by the health watch. Preserve that existing work and rebase its migration onto the current chain when integrating it.

### M43.4 — fourth round CLEAN, 2026-12-19

The owner authorized independent review until clean for all remaining steps. A fresh reviewer verified the normal profile-less redeployment, configured-but-disconnected label, failed send and per-node clearing, plus the test rule IDs. Ruff and twelve independent tests passed. The reviewer confirmed the preceding Linux results and teardown. No outstanding findings or running agents for M43.4.

## M43.5 — third round CLEAN, 2026-12-20

AI Kit ran a held implementer and three fresh reviewers with Codex CLI model `gpt-6.2-astra` in local mode. No agents remain running for this step. Both High findings concerned the health stand's exclusive lease. Direct `make test-e2e` now checks it before contacting the panel. A Docker query failure stops the caller. The owning gate, another caller and an unavailable engine were checked on the isolated Linux Docker engine.

- Use `M43_HEALTH_WALK=1` for the acceptance stand and driver. Begin with the empty panel, then use `scripts/acceptance/health-watch.sh setup` for disposable entry and leaf nodes. Real Xray and AmneziaWG containers carry synthetic traffic. SSH administration, Telegram, the TLS site and the HTTP measurement endpoint are local fixtures.
- The probe now reads complete SOCKS replies and honors HTTP content length. The stand uses explicit routing to the synthetic measurement address. Both nodes were healthy before faults. Cutting the hop left both ports up and produced a single hop alert. Simultaneous hop and fetch failures now select the hop. The walk also checked a dropped probe, transport and SSH outages, a failed tunnel fetch, delivery retry, recovery, panel counts and subscription isolation.
- Linux passed 1,512 control and 1,308 edge cases with five skips. The regular E2E run passed 271 with ten MinIO skips and the isolated scenario deferred to its own stand. That walk passed twice, once on its own and once under `make e2e-verify`. After the two lease fixes, 773 infra tests passed. The reviewer independently checked 24 lifecycle cases. One non-blocking traceability note is recorded in carry-over.

### Spec sync repair — 2026-12-20

The first final check could not associate HW-31 with its test. A dedicated control test checks the outgoing down and recovery messages separately for the presence of the name and the absence of the node address and port. Linux passed 1,513 control tests with two WireGuard skips. The AI Kit rule check passed. The independent reviewer returned CLEAN in one round. The implementer and reviewer used the same CLI model as M43.5. No agents remain running for this repair.

### Acceptance — 2026-12-20

Round 1 stopped before a report. Round 2 confirmed the owner's scenario but could not verify the rendered subscription or the source-only grep. A separate reviewer searched tracked and new production files for hardcoded monitored addresses, ports and thresholds. The reviewer verified that the stand checks the decoded two-route subscription and rejects either probe identity. Round 3 used a fresh database and the documented setup check. It matched live listener ports and configured thresholds against observations, including the separate source check. AI Kit returned GOOD after 45 browser actions in eight minutes. Both nodes finished healthy. The tested data plane used Reality with an AmneziaWG hop. Telegram, node administration and the external measurement service were simulated. See [the verdict](acceptance-verdict.md) and [the panel capture](../../c4/screens/nodes.png).
