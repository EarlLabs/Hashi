# M42 — approved Telegram users manage their links

Requested 2026-12-06. Baseline: `934d43864b00108138cc243765456fb5d17ec8f1`.

The owner admits users by Telegram username and removes their access. Approved
users, including the owner, list, add and revoke their own independent links.
The existing configured limit (default five) applies across panel, API and bot.

1. Persist an optional Telegram admission beside a User through migration 0013.
   An admission starts with a normalized username and binds once to the numeric
   sender ID from a direct private message. Bound IDs survive username changes;
   another account taking the old username cannot inherit access. Before the
   first binding, approval necessarily means the current holder of that username.
2. Owner commands: `/adduser @username`, `/users`, `/removeuser @username` or
   the User ID from `/users`. Preserve legacy nickname-only `/adduser` behavior.
   Removal revokes every link and pushes withdrawal; re-admission creates a new
   User and fresh credentials, never revives old links.
3. Personal commands: `/links`, `/addlink <label>`, `/removelink <link-id>`.
   `/start` and `/help` explain the available commands. Owner personal access is
   created on first personal command, or claims their existing admission.
4. Verify admission, binding, owner self-service, authorization isolation,
   limits, single-link and whole-user withdrawal, migrations, failure reporting
   and deployed polling with the stand's fake Telegram. Run the independent
   review loop, document results and open a PR to develop.

Security: only direct private human messages; unknown/revoked accounts stay
silent; forwarded/edited/group/business messages cannot act. Owner authority
comes only from the configured numeric owner ID. Personal operations derive
their User ID from the bound account, never command input. Node diagnostics and
other users' identifiers/links remain owner-only. No payloads or credentials
are logged. No public registration, new dependency or production deployment.

Acceptance includes red-first evidence for the new bot workflow and rejection
of cross-user link IDs and owner commands. Existing owner node commands remain.
