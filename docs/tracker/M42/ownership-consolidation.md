# Existing links consolidated under five users

2026-12-06. After deployment, the owner requested grouping the existing device
accounts into five users, naming their links by device and identifying the bot
egress account. This is an operational data change; application code and schema
remain at the deployed release.

The running Telegram bot egress interface's public key matched the public key in
one existing AmneziaWG credential. That identifies the service account as the
Hashi bot's outbound tunnel. No traffic, peer endpoints or private keys were
printed or recorded during this check. It remains a separate service user.

## Applied change

- Five existing User IDs were retained and renamed to the owner's requested
  names. Their link counts are 4, 2, 3, 1 and 1.
- Subscription and credential ownership was moved together. Six redundant User
  records were deleted only after checking that no dependent rows remained.
- Existing subscription IDs, tokens, credential IDs, key material and tunnel
  addresses were preserved. Only ownership, display labels and update timestamps
  changed. Link limits retain the configured default of five.
- The consolidated owner's User is bound to the already-configured numeric
  Telegram owner ID. No username was guessed for another person, and no new link
  or credential was issued.

The exact executed mapping is retained in the ignored local
`secrets/operations/regroup-users-20261206.py` (mode 600). Personal labels and
host coordinates are not committed in this record.

## Verification

An encrypted offsite backup (`hashi-20261206T181337Z.sql.gz.age`) was accepted
before the change. The full operation was rehearsed on an isolated production
copy, then run in one guarded transaction against production. The transaction
locks identity and ownership writes, rejects unexpected users or bindings, checks
link limits and foreign-key ownership, and checks preserved material before commit.

Both subscription formats were rendered before and after the operation: all
22 responses had identical payloads, including archive members. All 11 links and
55 credentials were retained. The configured owner resolved to the consolidated
User, and the real `/links` handler listed all four renamed devices with the
correct limit; its replies were captured in memory, never sent to Telegram.

The first rehearsal exposed a verification-script count that included the help
text's example command. The check was corrected to count only actual link-ID
commands; a fresh production-copy rehearsal then passed before live application.

After the live transaction, all 11 links passed public HTTPS checks. Bot `getMe`
succeeded, and the panel, bot and egress remained healthy without service restarts.
The temporary database was removed, and the completed arrangement was backed up
offsite as `hashi-20261206T182114Z.sql.gz.age`, with matching upload bytes accepted.
The owner may now use `/links` for the existing devices. Other people's Telegram
admissions need their actual usernames; consolidation alone grants no bot access.
