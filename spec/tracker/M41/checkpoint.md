# M41 — implementation checkpoint, 2026-12-05

Status: stopped at the owner's request; unfinished and not accepted. The owner asked
to commit/push the work already done and record its current state. No production
deployment or production database migration was performed.

## Request and implemented shape

The current request is one user with multiple links and a configurable default limit
of 5. The code already had `User` and `Subscription`; this checkpoint reuses them.
Each subscription is now a labelled independent link. Credentials reference that link,
so different links have distinct identities and tunnel addresses. User revocation
withdraws every link; link revocation withdraws just that link and releases its slot.
Creation and revocation commit first, then apply affected nodes and report failures.

`HASHI_DEFAULT_USER_LINK_LIMIT` defaults to 5 and is passed through Compose. A nullable
user override follows that default when unset. Adding links and changing a user's
limit lock the user row; a limit below the user's active count is refused. Lowering
the global environment default preserves existing links and prevents new ones while
the count is at or above the new limit. The limit counts live links, not URL formats.

Migration `0012` preserves existing token bytes, credentials and addresses, assigning
credentials to the user's existing live subscription. It refuses ambiguous legacy
records with credentials and other than one live subscription. Downgrade refuses
multiple live links for one user. The singular subscription API returns the oldest
active link for compatibility.

The API lists, adds and revokes links and sets/resets a user limit. The Users screen
shows counts and offers a management dialog; bearer URLs are displayed only on
request. Address pools count links, and host delivery renders per link. The runbook
and environment template describe these behaviors.

The older M41 proposal is broader: separate config/group tables, group limits,
moving existing devices between users, and `/addconfig` are not implemented. The
current session used independent links and per-user overrides as stated assumptions;
the owner did not separately answer those design questions before stopping work.

## Verification actually run

- Red-first: the first new control test failed with 404 at the missing links endpoint.
- Initial full control run: **1,343 passed, 2 skipped, 3 failed**. Failures were an old
  migration fixture lacking `subscription_id` and two audit expectations. Subsequent
  edits updated the migration fixture and action vocabulary, but did not complete
  every wording update.
- Latest focused run (`test_user_links.py`, `test_migrations.py`,
  `test_the_console.py`, `-x`): **170 passed, 1 failed**. All new link tests and all
  migration tests passed before the remaining failure:
  `test_the_audit_screen_names_what_the_operator_changed` still expects
  `user mira revoked — link is dead`; output says `all links are dead`.
- The new link tests cover the default limit, concurrent additions, overrides,
  revocation freeing a slot, per-link credential isolation, whole-user revocation,
  authentication and cross-user IDs, panel HTML escaping and URL disclosure,
  separate WireGuard addresses, pool exhaustion/reuse, granting existing links when
  applying a node, and per-link host delivery matching central delivery.
- Migration tests include byte preservation, schema/model agreement, round trips,
  and refusal to downgrade users with several live links. Test cleanup was adjusted
  to remove the legacy `friends` table after old-revision downgrades.
- New deployed HTTP scenario `test_a_user_has_many_links.py`: **1 passed** against
  the isolated Docker stack. Native ARM boot failed because the existing AmneziaWG
  image has no ARM manifest; `DOCKER_DEFAULT_PLATFORM=linux/amd64 make e2e-up` worked.
  That image predates the last wording/test-only edits. Full e2e was not run.
- Latest lint run over `control`, `tests/control`, and the new e2e file passed.
- Native macOS edge run: **1,018 passed, 7 skipped, 1 failed, 5 errors**. Errors bind
  Linux loopback aliases such as `127.0.0.4`; the failed SSH refusal test timed out.
  Native infra run: **607 passed, 73 failed**, including GNU `date -d` and shell
  assumptions. These broad failures were not resolved or compared with a clean
  baseline in this session. They are not a successful gate.
- No independent review, browser walk, real-device traffic check, or production-copy
  migration rehearsal. `make verify` has not passed on this checkpoint.

## Local handoff

Work started from `develop` at `62faa8f`. The checkpoint is to be saved on `task/M41`.
The pre-existing untracked `uv.lock` is unrelated and is intentionally excluded.
No secret environment file was read or committed.

Temporary test output is on this machine at `/private/tmp/hashi-links-*.log`.
The disposable `hashi-e2e` stack and `hashi-links-test-db` container were started for
testing; they are not production resources. The former uses ports 54200/54232, the
latter 54132. No test process remains running at the stop checkpoint.
