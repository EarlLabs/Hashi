# M46 — spec draft
Ref: 2e8eeed

The automatic draft check passed with 91 warnings, ten rules awaiting tests and one planned endpoint, POST /panel/settings/link-limit. The [four scenarios](../../c4/link-limits.c4) cover the default, overrides, admission and restart.

[ADR 0009](../../decisions/0009-store-the-default-link-limit.md) sets the initial database value to 15 for upgrades and fresh installs. Retire the environment value. Preserve existing links and overrides, including an override equal to the current default. Distinguish at capacity from over limit. All callers use the current value at link creation, including concurrent requests.

No open design questions.
