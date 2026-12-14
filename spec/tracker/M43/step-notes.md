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

## M43.2 — schedule and state (built, NOT yet reviewed: round 1 was stopped by the owner on 2026-12-14)
- The loop is `health_watch.watch_forever`, started in the lifespan. It sleeps, then runs a pass. Settings: `health_watch_interval` (default 60; 0 turns it off), `health_down_threshold` (default 3) and `health_up_threshold` (default 2). The old `services/health.py` re-measure loop is kept.
- Passes run per node, each in its own session, through `run_node_checks`. A node whose checks raise does not lose the rest of the fleet's pass.
- Migration 0015 adds three tables. `node_health` holds status, streaks, `checked_at`, `changed_at` and the hop reading. `node_health_results` holds the last pass, one row per check. `health_alerts` holds `kind` down/up, `delivered_at`, `attempts` and `last_attempt_at`.
- For M43.3: `health_watch.pending_alerts(session)` returns undelivered alerts, oldest first. Say what is true NOW, from `NodeHealth` and `NodeHealthResult`; send one message per node and mark all its pending rows delivered.
- For M43.4: no `NodeHealth` row means "not yet checked". "Not delivered" means `delivered_at` is null and `attempts > 0`. The "apply this node" text keys off `check == "tunnel"` with `reason == "probe-credential-not-placed"`.
- For M43.5: the watch is on by default, so pin `HASHI_HEALTH_WATCH_INTERVAL` on the stand.
