# M41 — independent review round 1, 2026-12-06

Reviewed range: `62faa8f..30433c5`. Round cap: 3. Reviewer had no conversation
history and was instructed to read and test without editing repository files.

| Severity | Location at reviewed commit | Finding | Resolution for round 2 |
|---|---|---|---|
| Critical | `control/app/services/revocation.py:262` | After the last link's revocation fails to update a node, whole-user revocation falsely confirms success. Independently reproduced: link revoke returned incomplete; user revoke returned `complete=true`, no updated nodes, and "access withdrawn everywhere." Deleted credential rows erase affected-node inventory while the user remains active. | Under the user lock, detect earlier revoked links before whole-user withdrawal. Preserve uncertainty in the outcome and refuse confirmation of earlier withdrawals. Add API and panel regression coverage. |
| Medium | `control/app/panel/routes.py:3010` | Adding a link without serving nodes computes an empty-configuration notice but discards it. | Include the computed notice in the success toast. |

Reviewer independently ran lint and all static zones: control **1,355 passed,
2 skipped**; edge **1,010 passed, 21 skipped**; infrastructure **680 passed**.
Control required network/socket permissions, edge required root for `wg-quick`,
and infra required an ordinary user for file-permission tests. The corrected
invocations passed. Xray and AmneziaWG upstream checker coverage remains skipped.

The reviewer did not independently verify full `make verify`, browser acceptance,
or real-device traffic. No repository files were edited by the reviewer.

The worker also reproduced the critical finding before the fix: the regression's
`complete is False` assertion failed because the API returned `True`. After the
fix, all 15 link tests passed, including API and panel cases. Final broad checks
and a fresh independent review are required next.

VERDICT: 1 critical, 0 high
