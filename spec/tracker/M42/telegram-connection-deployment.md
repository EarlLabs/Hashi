# M42: existing-user Telegram connection released

## Review and release

Baseline `b3385af`; implementation `97ba8487f1b193ba3dc1ffab5fb3a7d3965789de`.
Independent review round 1 of 2 converged **CLEAN**, with no findings, carry-over
or disagreements. The reviewer independently ran `make test-control`: lint clean,
1,394 passed and two expected protocol-capability skips in 358.58 seconds.
The implementation gate passed the same tests in 277.20 seconds. Eight deployed
Telegram scenarios passed in 61.04 seconds. Red-first evidence is recorded in
[the fix record](telegram-connection-fix.md).

Local broader checks encountered existing macOS incompatibilities: edge tests
could not bind Linux loopback aliases and one SSH-error test timed out; infra
tests use GNU `date -d`. No unrelated platform changes were made. All four native
Linux jobs passed on the exact implementation commit:
[CI run 47700502896](https://github.com/EarlLabs/Hashi/actions/runs/47700502896).
Control took 39 seconds, edge 31 seconds, infra 1 minute 29 seconds, and full e2e
10 minutes 17 seconds.

[PR #20](https://github.com/EarlLabs/Hashi/pull/20) merged into `develop` as
`9816673a9cda24cdd44dc7ae6680f5b633bdd68e`. Its tree is identical to `97ba848`;
`main` was fast-forwarded and pushed under the owner's standing release request.

## Production account repair

An explicit owner-requested repair attached the duplicate admission to its
intended existing User and connected the second supplied username to another
existing User. The duplicate's additional link and credentials were retained,
then the empty duplicate User removed. No numeric account ID was invented.

An encrypted offsite backup succeeded at 20:10:07 UTC. The guarded transaction
first rehearsed with rollback, then committed. Subscription and credential row
hashes, excluding ownership, matched before and after; existing User records and
the owner's Telegram binding were unchanged. Result: five Users, 12 links,
60 credentials and zero credential/subscription ownership mismatches. A second
encrypted offsite backup after the repair succeeded at 20:48:10 UTC. These upload
results are not claims of a restore from the offsite bucket.

Personal identifiers and operation scripts stay outside version control.

## Application deployment and live checks

Deployment ran **2026-12-06 21:09:34–21:10:00 UTC** on the configured replacement
entry/panel host, using `make up-panel-over-ssh PROFILES=telegram-bot` and the
staged `97ba848` source. The running control and bot image filesystem layers match
the prebuilt release. Rollback image tags and a source archive were retained.
Schema remains `0013`; default link limit remains five.

Live verification passed:

- All five Users, 12 subscriptions and 60 credentials preserved across deployment.
- `/users` shows both requested admissions under the intended existing Users.
- Repeating `/connectuser` for both mappings succeeds without creating anything.
- All 12 public HTTPS subscription links return 200; invalid tokens and the public
  panel return 404.
- Control, bot and egress are healthy; Telegram `getMe` succeeds; bot logs have
  zero error/traceback lines after startup.
- Node services, PostgreSQL, Caddy and bot egress retained their container IDs and
  start times across this deployment.

Bot replies were captured in memory; verification sent no real Telegram messages.
The recipients bind their numeric accounts by messaging the bot themselves.
