# M42 — independent review round 1

Reviewed checkpoint: `3d3d6ec` against baseline `934d438`.

| Severity | Location | Finding | Resolution |
|---|---|---|---|
| Critical | `control/app/services/telegram_accounts.py:97` | A revoked numeric binding takes precedence over a fresh admission after a rename, and blocks owner personal recovery after panel revocation. | Replace only an inactive binding when a separate live admission matches the sender's current username, or the configured owner requests personal access. Keep the old User and links revoked. |

Reviewer independently ran `make test-control`: lint clean, 1,379 passed,
two protocol-declaration skips, 304.63 seconds. It then ran both newly added
regressions against the unchanged implementation: both failed at the expected
`1 / 5` personal-link reply assertion (empty response), 0.70 seconds.

No owner/admin or cross-user access bypass was found; withdrawal reporting used
the existing confirmed outcomes. No medium/low findings.

VERDICT: 1 critical, 0 high
