# M46 — verified 2026-12-20

Operators set the default in Settings and set or clear an override in Manage links. Migration 0019 starts the default at 15 even on an upgrade. Existing links and overrides stay intact. The panel and bot read the live value. Lowering a limit blocks new links at capacity while allowing the user to revoke one.

The four steps passed independent review in 2, 2, 1 and 2 rounds. The [acceptance walk](acceptance-verdict.md) covered all six criteria in round 2 with 61 actions. An empty stand could establish only the fresh-install case in round 1. Round 2 included a separate populated PostgreSQL migration trial checking existing link and credential values. The synthetic user and bot checks used the isolated stand. No deployment ran.

Linux `make verify` passed 3,970 cases. Control passed 1,579, edge 1,312, infra 803 and the regular end-to-end suite 274. The isolated health and private scenarios passed separately. Five static and ten MinIO checks skipped. The two isolated scenarios also appear as skips in the regular count. The dedicated restart check passed on the reserved stand.
