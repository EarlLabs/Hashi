# Bot inventory includes every user

Follow-up to the owner's `/users` reply showing only the configured owner, after
the five-user consolidation. Baseline: `766170b`; unrelated untracked `uv.lock`
is untouched. Branch: `task/M42-user-inventory`.

The inventory joined from Telegram admissions, so panel-created and consolidated
users without admission disappeared. It also replaced the configured owner's
User name with the literal "Owner". The fix lists all User records by name,
active link count and effective limit, and shows Telegram status separately.
It grants no admission or ownership. User-ID removal uses the existing revocation
service for panel-only users as well; the configured owner's account is protected.

Three focused regression tests failed against the prior implementation: missing
user inventory, refusal to remove a panel-only user, and the empty-inventory reply.
The deployed scenario also failed at the missing panel user against the prior bot.
The scenario checks that removing one user withdraws both of their links while
another user's link remains available.

Verification: `make test-control` passed lint and 1,384 tests, with the two expected
WireGuard capability skips, in 266.15 seconds. All seven deployed Telegram
scenarios passed in 52.24 seconds. Independent review found zero critical/high
issues and independently passed lint and 1,384 tests (two expected skips) in
266.06 seconds. Its one Medium finding was stale `/help` wording; corrected to
describe all users, counts and Telegram status. The 56 owner-command tests passed
after that wording correction. No review finding remains unresolved.

Native Linux CI and production rollout are pending.
