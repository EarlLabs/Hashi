# M44 — spec review

Compare draft `1b60933` with sync `9170179` using `git diff 1b60933..9170179 -- spec/c4 spec/contract/openapi.json spec/decisions`. Open the diagrams with `npx -y likec4@1.61.1 start spec/c4`. Both project review gates are automatic.

## Changes since the draft

- P-1 records how saving the same assignment repairs unfinished delivery without recording another ownership change.
- P-2 makes the dedicated hop request explicit. Select a listener template when several qualify. Placement supplies a port when the operator omits it.
- P-3 shows when a route needs apply. Both hop ends and the bound listener must be current. Publication preserves the dedicated path under ADR 0004.
- P-4 identifies the device on the disposable network as the traffic source. This test makes no geographic reachability claim.
- P-5 records subscription metadata, selection by entry name, how older subscriptions appear, the foreground SOCKS listener and the operator's choice of exit observer.

The generated contract covers 77 paths, including GET and POST on `/panel/nodes/{node_id}/owner`. The [final check](spec-check.txt) passed 10 scenarios, 97 steps and 48 cited rules. Of 94 warnings, 91 concern operations without a scenario. The entry, leaf and private-node containers lack path metadata. No questions remain open.

## Acceptance

The [independent walk](acceptance-verdict.md) passed in round 2. The first attempt stopped during provisioning because the build tool could not write its activity file. The second used a disposable build directory. See the [inspection scope](spec-deviations.md) for the loopback and fixture literals the search found. The Mac shell checks and the Linux traffic checks cover different environments.
