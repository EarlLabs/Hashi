# M41 — implementation outcome, 2026-12-06

The owner's resumed default-five request is implemented and independently reviewed.
The code is ready for a review PR to `develop`; this is not production acceptance.
The December 5 checkpoint and carry-over remain unchanged as records of that stop.

## Delivered scope

The existing `User` owns multiple labelled `Subscription` links. Each link has
separate credentials and tunnel addresses. Creating a user creates one initial
link. The active-link limit defaults to 5 through `HASHI_DEFAULT_USER_LINK_LIMIT`;
an optional per-user override is editable in the API and **Users → manage links**.
Revoked links release slots. Limits below the current active count are refused.

API and panel operations list, add, show and revoke links and set/reset a limit.
Revoking a user withdraws all their links. Delivery renders the requested link;
the legacy singular API returns the oldest active link. Migration `0012` preserves
existing token, encrypted credential and address bytes, refuses ambiguous legacy
ownership, and refuses downgrade with multiple live links for one user.

Mutations commit before node pushes and report incomplete pushes. Whole-user
revocation conservatively remains unconfirmed if links were revoked earlier:
their former node mappings are no longer retained. Operators must complete any
failed withdrawals by applying the affected nodes. This limitation also prevents
reconfirming earlier successful link withdrawals; it is documented in the runbook.

Groups, moving existing links between people, a fleet settings editor, unique
labels within a user, and bot `/addconfig` from the older proposal are deferred.

## Verification

| Final check | Observed result |
|---|---|
| Control lint and real-Postgres suite | 1,356 passed, 2 expected skips |
| Edge lint and Linux suite | 1,010 passed, 21 optional checker skips |
| Infrastructure lint and Linux suite | 680 passed |
| All deployed control scenarios on a clean disposable stack | 86 passed |
| Focused link suite, including successfully provisioned access before a failed revocation | 15 passed |
| Independent review | Converged clean in 2 rounds; all static gates rerun independently |

Red-first evidence: the initial link endpoint test failed with 404 before it
existed. Temporarily disabling the active-link guard inside the disposable deployed
container made the many-links scenario fail with 201 instead of the expected 409;
restoring it made the scenario pass. The review regression failed because a user
revoke returned `complete=true` after a failed link revoke; the fix passes for
both API and panel. The final deployed scenario also asserts the default of 5 and
the conservative whole-user revocation result.

The first resumed control failures were one stale material-wording assertion and
two pool-count wording failures; these are fixed. Linux infrastructure initially
failed seven file-permission tests as root; all passed as an ordinary user.
Repeated deployed control runs without resetting the stand left duplicate port
fixtures, old audit events and oversized bot responses; both final clean-stand
runs passed all 86 scenarios, including the final review fix.

**Full `make verify` has not passed.** The broad native macOS e2e attempt reported
20 failures, 29 errors, 200 passes and 10 skips. It included missing Linux tools,
shell differences, mixed image architectures, and the two control expectations
subsequently fixed. Full cross-zone e2e still needs a native Linux run. The Linux
edge run lacks optional Xray/AmneziaWG checker coverage. Browser verification was
attempted but the browser access host was unavailable. No real-device traffic,
Russian-network behavior or production-copy migration rehearsal was verified.

## Review and publication

Baseline: `62faa8f`. Saved stop checkpoint: `9c53180`. Resumed regression fixes:
`30433c5`. Review fixes: `af37348`.

- [Round 1](review-round-1.md): one Critical false-success report and one Medium
  missing notice; both fixed.
- [Round 2](review-round-2.md): clean, both fixes verified, no remaining findings.

New API surfaces inherit operator authentication; panel routes inherit session
authentication. Link lookup verifies ownership. Unknown/revoked bearer tokens
remain 404. Link labels are bounded and escaped, and inventory HTML contains no
bearer URLs. No new traffic/DNS logging or runtime dependency was introduced.

Publication uses `task/M41` and targets `develop`. Owner merge and deployment are
separate steps. No production deployment or production migration was performed.
The pre-existing untracked `uv.lock` is unrelated and remains excluded.
