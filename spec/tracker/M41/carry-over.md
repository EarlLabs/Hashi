# M41 — remaining work at the owner's stop, 2026-12-05

Resume only when the owner asks. This is an unfinished checkpoint, not a release.

1. Reconcile the current default-five link request with the older M41 proposal.
   Groups, moving existing device links to another user, a fleet settings editor,
   unique labels within a user, and bot `/addconfig` are absent. Do not silently
   claim the older proposal's acceptance criteria are met.
2. Fix the remaining audit expectation in `a_trail` /
   `test_the_audit_screen_names_what_the_operator_changed` in
   `tests/control/test_the_console.py`: it still expects singular "link is dead".
   Check user-revocation toast/confirmation wording for the same terminology.
3. Finish the panel review: link mutations currently return the management dialog
   and an inline status; review integration with the existing `_mutation` toast and
   banner conventions, retained form values on refusals, labels/spacing, and mobile
   layout. No browser walk has happened.
4. Review concurrency and failure cases beyond the passing tests: simultaneous
   add/revoke/apply, partial node-push failures, and retry messaging. Review the
   migration's deliberate refusal of ambiguous legacy records and the redundant
   credential user/link ownership fields. No independent review has happened.
5. Re-run the full control suite after final fixes. The latest focused run stopped
   after 170 passing tests and one failing audit expectation; the full suite was
   not rerun after subsequent fixture/wording changes.
6. Run edge and infra in the Linux environment used by CI, rebuild the e2e image
   with the final tree, and run the complete verification gate. Native macOS broad
   checks are red; no clean baseline comparison was completed. The one new e2e
   scenario passed, but that is not full acceptance.
7. Rehearse migration `0012` on a restored production copy before deployment and
   verify each existing subscription still returns the same device material.
   Real device/tunnel behavior and the owner's acceptance remain unproven.

Evidence and exact observed counts: [checkpoint.md](checkpoint.md).
