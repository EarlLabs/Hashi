# M42 — production deployment completed

2026-12-06. The owner supplied the replacement entry/panel host after the
[documented historical address proved unreachable](deployment-access.md).
SSH succeeded with the operator's existing key. Current host coordinates are in
the ignored local `secrets/production-host.txt`; no address or credential is
committed here.

## Release and preparation

- Deployed `2936fa1`, containing the reviewed M41/M42 implementation and subsequent
  documentation. PR #18 and native Linux CI evidence remain in [merge.md](merge.md).
- The archive installation is `/opt/hashi-control`, owned by root on this host.
  Its production code matched the pre-M41 baseline; there were no custom code
  changes to overwrite. No files had been deleted by the new release.
- Preserved the existing public compose overlay and `telegram-bot` profile:
  public delivery on 80/443, private console on loopback, and mandatory bot egress.
- The encrypted backup `hashi-20261206T165629Z.sql.gz.age` was accepted by the offsite
  store with matching upload bytes before deployment. Old application images and
  a code archive were retained for recovery.

## Migration and cutover

An isolated copy of the production database was migrated from 0011 to 0013 using
the release image. All 11 users, 11 subscriptions and 55 credentials were retained.
Hashes over every original field matched before and after, including encrypted
tokens, credential material and tunnel addresses. No ambiguous legacy ownership
or invalid credential-to-link ownership was found. The configured default is 5.

The bot and control service were stopped for a final database snapshot, then
`make up-panel-over-ssh PROFILES=telegram-bot` installed the new release. Cutover
ran from **17:37:54 to 17:38:16 UTC**. The live migration reached 0013 and passed
the same complete original-row preservation checks. Both running application
images have filesystem layers identical to the rehearsed image.

VPN node services, Postgres, Caddy and the bot egress sidecar retained their
container IDs and start times. No node configuration was applied or changed.
The temporary rehearsal database was removed. A second encrypted offsite backup,
`hashi-20261206T174320Z.sql.gz.age`, was accepted after the successful upgrade.

## Live verification

- All 11 existing subscription URLs returned nonempty responses over public HTTPS.
- The private panel login returned 200; the public panel path and an invalid
  subscription token returned 404.
- Control, Telegram bot and bot egress healthchecks were healthy.
- Telegram `getMe` succeeded through the bot's network namespace. The poller
  started with no polling failures or unexpected errors in its startup log.

These are real-host deployment checks. No real Telegram commands were injected,
no admission or link was created for testing, and no messages were sent to people.
The owner-driven Telegram command/phone walk and visual panel acceptance remain
separate from the completed rollout and automated acceptance evidence.
