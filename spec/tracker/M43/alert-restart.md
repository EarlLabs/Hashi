# HW-30 restart check — 2026-12-20

The second bot startup timed out waiting for a worker deadline once on local Linux and once in [the main run](https://github.com/EarlLabs/Hashi/actions/runs/50596169418). The first delivery was already committed. Those results do not isolate the cause, so this is a test and diagnostics change only.

The check requires a fresh bot container at each startup during the outage. A separate recovery is queued with the bot stopped. The original node stays down and its delivered alert stays its latest transition. After a completed scan the test verifies the exact two receipts in order on both fake endpoints and one committed attempt per alert. Failure output reports the phase and bounded state without printing traffic or message contents. Starting dependencies would wait on the deliberately unhealthy leaf.

AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and two review rounds. Round 2 returned CLEAN. No agents remain running for this fix. The infra suite passed 800 tests. Three consecutive isolated Linux end-to-end runs passed with the original 120-second deadlines. No production change or spec deviation.
