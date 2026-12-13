# Bot user inventory fix — merged and deployed

2026-12-06. Follow-up to [implementation](inventory-fix.md) and
[independent review](inventory-review.md).

[PR #19](https://github.com/EarlLabs/Hashi/pull/19) merged into `develop` as
`ef1ae87f4074081446b01968f08b70b0acea0138` and was promoted to `main`. Its tree is
identical to `69216b544e4085d99d6e37b2516f931765457e76`, which passed all four
[native Linux CI jobs](https://github.com/EarlLabs/Hashi/actions/runs/47692587479):
control (37 s), edge (31 s), infrastructure (1 m 25 s) and end-to-end (10 m 12 s).

Before deployment, the encrypted database backup
`hashi-20261206T191822Z.sql.gz.age` was accepted offsite with matching upload bytes.
The final image was checked against production in a read-only database session:
the actual dispatcher produced the five-user inventory, with the owner's name
and correct link counts. Replies stayed in memory; no message was sent to Telegram.

The image was deployed using the existing public compose overlay and bot profile.
Cutover and checks ran from **19:55:30 to 19:55:58 UTC**. The live dispatcher check
passed again, both application images matched the checked release's filesystem
layers, and the original stored material remained unchanged: schema 0013,
five users, 11 links and 55 credentials. There was no schema migration in this fix.

All 11 existing links passed public HTTPS checks. The public panel path and an
invalid token returned 404; bot `getMe` succeeded, the poller started without
failures, and control, bot and egress healthchecks were healthy. VPN node services,
Postgres, Caddy and bot egress retained their container IDs and start times.

`/users` now lists every User by name, count/limit and Telegram status, including
users created outside Telegram. Removal by User ID uses the existing withdrawal
service; only the configured owner may invoke it, and that owner's bound account
cannot remove itself. No additional Telegram access was granted during deployment.
