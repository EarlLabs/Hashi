# M46 — spec review

Compare draft `2e8eeed` with sync `bbfc7c0`. Both project review gates are automatic.

The synced scenarios cover the Settings and Manage links forms, rejected session tokens, inherited and explicit limits, refusal when a default is missing and an immediate link removal after a capacity refusal. The stand uses two users and checks saved limits and issued links again after restart.

The regenerated contract covers 78 paths, including POST /panel/settings/link-limit. The [final check](spec-check.txt) passed 14 scenarios, 125 steps and 58 cited rules. There are 90 warnings about uncovered operations and existing container metadata. No questions remain open.
