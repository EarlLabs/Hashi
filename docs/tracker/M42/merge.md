# M42 — merged release and deployment status

2026-12-06. The owner requested merge and deployment.

[PR #18](https://github.com/EarlLabs/Hashi/pull/18) merged into `develop` as
`2478c06d9d569d21e235c63b9889e88588af87bb`. Its tree is identical to the reviewed
`c58958a`, whose [native Linux CI run](https://github.com/EarlLabs/Hashi/actions/runs/47665619126)
passed control, edge, infrastructure and complete end-to-end acceptance.
The release was fast-forwarded to `main`, following the owner's main-branch
instruction; both branches were pushed and synchronized.

Deployment is authorized but not performed. The runbook gives placeholder SSH
targets; no production target is recorded in the available deployment records.
The known local service is the disposable acceptance stack. The owner was asked
to identify the production SSH host/alias and installation path, or specify
localhost. No production host was guessed or changed.

Once the target is supplied: inspect its current release, compose overlays and
schema; preserve its existing publication and bot egress; back up and rehearse
any pending data migration; deploy the merged tree; verify health, migration
revision and the bot process. The real Telegram/phone walk remains separate
from automated stand checks.
