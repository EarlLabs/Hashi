# M43 — spec draft
Ref: 10637cd (first draft d020fc3; the owner's answers written in at 10637cd)

**Gate:** `spec.gates.draft` is `auto`, so the orchestrator approved this draft on
2026-12-14. Two of the draft's ten open questions were the owner's to decide, and
the owner answered them before the build: Q-2, a separate prober container, and Q-8,
a second egress for alerts, with failover. The owner also accepted the
orchestrator's proposed defaults for Q-1, Q-3, Q-4, Q-5, Q-7, Q-9 and Q-10. Q-6
(one message per node, no special case) is the orchestrator's choice and follows
from keeping state per node.

## Report 1 — the draft (d020fc3)

Five scenarios, 24 HW rules (HW-1…HW-24), ten open questions, no new endpoints.
Draft check: `RESULT: OK`.

- W-1 One pass of checks against one node (M43.1): plain level (TCP plus the
  transport's handshake), inside level (a real tunnel with the probe credential, a
  known URL, the exit address checked), the hop read over SSH, and SSH for apply.
- W-2 The probe's own credential: placed by apply and by key rotation; never in
  `/sub/{token}`, user counts or link limits.
- W-3 The watch decides a node is down, or back (M43.2): thresholds, a lost probe,
  a new node, a restart, the whole fleet failing, the watch stopping.
- W-4 The owner hears about it in Telegram (M43.3).
- W-5 The owner reads each node's health in the panel (M43.4).

New files: `spec/c4/health-watch.c4`, ADR
`spec/decisions/0001-node-health-probed-from-the-panel-host.md`; `system.c4` gained
`Health watch` and `Nodes screen`.

Points the spec-writer left for the builder:
- `control/app/services/health.py` already holds a finding re-measure loop that
  overlaps with the new watch.
- The existing `Credential` table is tied to a user's subscription, so where the
  probe's credential is stored is a choice for M43.1.

## Report 2 — the owner's answers (10637cd)

Every ❓ is resolved in place; the draft check gives `RESULT: OK` (5 scenarios,
55 steps, 32 rules). It has two new warnings, both expected: `hashi.alertEgress`
has no path yet, and `deploy/prober` does not exist yet.

Rules added: HW-25 (Q-1, a node that leaves the watched states while down stops
being watched, and nothing is sent), HW-26 (Q-2, the prober container; the control
container gets no NET_ADMIN and no client binaries), HW-27 (Q-4, no probe
credential yet counts as "could not ask"; the panel says to apply the node), HW-28
(Q-5, state per node), HW-29 (Q-6, one message per node), HW-30 (Q-8, own egress
first, then the second alert egress; "not delivered" only when both fail), HW-31
(Q-9, the node's name only), HW-32 (Q-10, retries carry only the node's latest state).

Rules changed:
- HW-5: the expected exit is the exit node's record address.
- HW-10: only active and degraded nodes are watched.
- HW-23: "not delivered" means both egresses failed or no bot is configured.
- HW-24: the panel lists the checks failing now (plural).

Choices the spec-writer made inside the answers:
- The bot process sends; the watch records the alert in Postgres and the bot picks
  it up.
- A retry after recovery tells the owner the node is up.
- A timed-out send that did land can reach the owner twice. This is recorded in
  HW-32's notes.

Also added: containers `Prober`, `Bot egress` and `Second alert egress` in
`system.c4`, plus ADRs 0002 (prober container) and 0003 (second alert egress),
both recorded as the owner's decisions.
