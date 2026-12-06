# M42 — implementation outcome

Implemented on `task/M42` from baseline `934d438`. Checkpoints: `3d3d6ec`
(implementation) and `deac684` (review fix). Independent review converged clean
in two rounds. Integration targets `develop`; no production deployment occurred.

The owner approves a Telegram username with `/adduser @username`, lists admissions
with `/users`, and removes a user with `/removeuser @username` or User ID.
Approved users and the owner list, create and revoke their own links with
`/links`, `/addlink <label>` and `/removelink <link-id>`. M41's configured default
of five and per-user overrides apply; node pushes and withdrawal warnings are
preserved. Existing nickname-only creation and owner node commands remain.

Migration 0013 adds the optional Telegram identity table. A pending username binds
to the numeric sender ID on the first direct private message. Bound IDs survive
username changes; a new holder of the old username cannot take over. Before first
binding, the admission means the current holder of that username. Removed users
need a new explicit admission; the owner's configured authority permits fresh
personal access. Neither path revives revoked Users, links or credentials.

## Verification

- `make test-control`: lint clean; 1,381 passed, two protocol-declaration skips
  (241.99 seconds). Reviewer independently repeated this: 1,381 passed, two skips
  (244.74 seconds), no database skips.
- 22 focused real-Postgres bot cases cover admission, binding races, username
  changes/reuse, malformed and indirect messages, owner/regular-user separation,
  cross-user link IDs, limits, rate bounds, node failure reporting and recovery.
- Six deployed Telegram scenarios passed in 31.69 seconds through the real
  poller/database/delivery and the stand's fake Telegram. The new workflow includes
  re-admission under a changed username and confirms old URLs remain 404.
- Red first: four initial dispatcher workflows failed against the earlier bot;
  the deployed workflow failed at missing approval. The reviewer reproduced both
  recovery regressions before the fix; both passed afterwards.
- Round 1: one Critical revoked-binding recovery issue, fixed. Round 2: clean.
  No medium/low findings, reviewer disagreements or unresolved implementation issues.

## Security and remaining acceptance

Owner authority is numeric and configured. Personal operations derive their User
ID from a bound, active account, and the link services enforce object ownership.
Indirect messages and unknown/revoked accounts cannot act. Personal replies hide
node diagnostics; messages and bearer URLs are not logged. Personal mutations
are bounded to six per minute per User in the running process. No new HTTP route,
listener or dependency was added.

The real Telegram/phone walk and production rollout remain open. CI evidence is
attached to the pull request; these local/stand results do not claim real-device
traffic or Russian-network availability.
