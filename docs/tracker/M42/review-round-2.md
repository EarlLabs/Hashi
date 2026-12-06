# M42 — independent review round 2

Reviewed checkpoint: `deac684` against baseline `934d438`.

| Previous issue | Verified | Evidence |
|---|---|---|
| Revoked numeric binding blocks renamed-user re-admission and owner recovery | Yes | Inactive bindings are replaced only for a matching live admission or configured owner. Both regressions passed; old links stay revoked and recycled usernames remain denied. |

Independent `make test-control`: lint clean, 1,381 passed, two expected
protocol-declaration skips in 244.74 seconds. No database skips.
`git diff --check` passed. No new findings; no medium/low carry-over.

VERDICT: CLEAN
