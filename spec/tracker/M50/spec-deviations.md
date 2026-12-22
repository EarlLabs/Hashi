# M50 — deviations

The built behaviour follows the approved draft. The process differs from the plan's general rules:

- The AIKit controller did not build this milestone. Its baseline needs Linux loopback addresses and an engine that runs the pinned amd64 images, and neither held on the owner's Mac. The orchestrator wrote the code directly, with one independent review.
- The full gate runs in GitHub CI on the pull request instead of on the Mac.
- No separate acceptance agent walked the stand. The change was deployed to production on 2026-12-22, and the owner closed the milestone on 2026-12-22.
