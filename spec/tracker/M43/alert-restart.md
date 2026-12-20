# HW-30 restart check — 2026-12-20

The second bot startup timed out waiting for a worker deadline once on local Linux and once in [the main run](https://github.com/EarlLabs/Hashi/actions/runs/50596169418). The first delivery was already committed. The [first PR run](https://github.com/EarlLabs/Hashi/actions/runs/50599530109) also timed out. The process and heartbeat were present without a completed worker scan. The cause remains unconfirmed.

The check requires a fresh bot container at each startup during the outage. A separate recovery is queued with the bot stopped. The original node stays down and its delivered alert stays its latest transition. After a completed scan the test verifies the exact two receipts in order on both fake endpoints and one committed attempt per alert. Failure output reports the phase and bounded state without printing traffic or message contents. Starting dependencies would wait on the deliberately unhealthy leaf.

## Dispatch update

The loopback experiment removed one local name lookup. The next GitHub attempt passed HW-30 and timed out in a separate panel bootstrap test. [A rerun](https://github.com/EarlLabs/Hashi/actions/runs/50603393835/attempts/2) then failed at the first HW-30 delivery. The bot heartbeat was fresh, another alert was pending, the secondary route responded and one transaction was idle. These observations cannot identify the exact send in progress. The proxy change was withdrawn.

Previously each pending node could delay the entire scan. The new worker handles up to four independent nodes concurrently. Each keeps its own ordered delivery and transaction. A primary attempt with a fallback has a total budget of 10 seconds, and the final route has 30 seconds. A scan still needs every dispatch to finish. A lost acknowledgement can cause duplicate delivery as described in HW-32.

AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and four review rounds. Round 4 reported zero Critical or High findings. No agents remain running for this fix. The aggregate has no deployment configuration change or spec deviation.

The initial diagnostic revision passed 800 infra tests and the local suite in CI order. With the new worker, Linux Ruff and 19 focused dispatch and egress tests passed. Two consecutive outage scenarios on a new Docker Desktop stand passed with the original 120-second deadlines. Full GitHub verification of this change remains separate.
