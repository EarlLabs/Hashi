# M42: connect Telegram to an existing User

The owner reported that approving a Telegram username for an existing person
created a second User. `/adduser @username` only had a creation path; the bot
offered no way to connect an existing User and its links.

The fix adds owner-only `/connectuser <user-id> @username`. `/users` includes a
command template for active users without Telegram access; help distinguishes
creating a new User from connecting an existing one. The service preserves the
User, its links, credentials and limit. It serializes identity changes with
admission/binding and locks the target User against concurrent revocation.
Repeating an identical connection preserves the bound numeric account ID;
conflicting usernames, replacement accounts, missing and revoked targets refuse.
There is no new HTTP surface, dependency or schema migration. No node push is
needed to attach an identity.

Baseline: `b3385af`. Unrelated untracked `uv.lock` is excluded.

Red-first proof: four dispatcher regressions failed against the baseline at the
missing connection action/refusal. The deployed scenario failed at the missing
connection reply against the previous bot. Initial sandbox-limited test attempts
could not reach local services; the recorded red-first results were rerun with
network access and failed on the intended behavior.

Eight deployed Telegram acceptance scenarios passed in 61.04 seconds. The first
full control run found three fixture errors: test code accessed ORM objects after
the dispatcher's expected rollback had expired them. Tests now retain scalar IDs
before refusals. The final control gate passed: lint clean, 1,394 passed and two
expected protocol-capability skips in 277.20 seconds. Independent review is pending.

The requested production metadata repair was rehearsed with rollback, then
committed after an encrypted offsite backup succeeded. A duplicate admission was
attached to the intended existing User, all its links and credentials moved to
that User, and its empty duplicate User removed. The second supplied username was
attached to another existing User. Numeric bindings were preserved; no identity
was invented or bound by the verification script. Five Users now own 12 links
and 60 credentials. All subscription/credential fields except ownership hashed
identically before and after; credential/subscription ownership mismatches are
zero. All 12 public HTTPS links return 200. No node was pushed or restarted and
no real Telegram messages were sent by verification tools. Personal identifiers
and the guarded repair script stay outside version control.
