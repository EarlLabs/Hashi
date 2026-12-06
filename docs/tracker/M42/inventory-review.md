# User inventory fix — independent review

Round 1 of maximum 2. Baseline `766170b`, implementation checkpoint `d006a1b`.
Reviewer followed the repository's `reviewer-strict` persona and review-loop skill.

| Severity | Finding | Resolution |
|---|---|---|
| Medium | `/help` described `/users` as "approved accounts" after the inventory expanded to all Users. | Corrected the help sentence; 56 owner-command tests passed afterward. |

Independent verification: `make test-control` passed lint and 1,384 tests, with
two expected WireGuard capability skips, in 266.06 seconds. The reviewer checked
the deployed scenario's inventory, two-link withdrawal and sibling-user isolation.
No critical/high findings and no unresolved findings after the wording correction.

Recorded reviewer verdict: `VERDICT: 0 critical, 0 high`.
