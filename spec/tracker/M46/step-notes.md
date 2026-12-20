# M46 — step notes

## M46.1 — 2026-12-20

Migration 0019 stores the initial default of 15 in row 1 of link_defaults. Previous environment values no longer apply. Overrides and existing links stay unchanged. Use `links.default_limit(session)` and `links.set_limit` in the panel. The API's `link_limit` is the nullable override. Use `effective_link_limit` for capacity.

Link admission holds the user row and reads the inherited value under a shared lock. Missing settings refuse creation. A bot refusal releases only the corresponding cooldown reservation. The earlier HW-13 assertion assumed a default of five. It now fills the available slots and requires the next request to return 409.

The first Linux control gate had 1,567 passes, two skips and the HW-13 failure. Linux Ruff and all 75 affected PostgreSQL tests passed after correction. The integrated gate remains for final verification. Retire deployment settings and update the runbook in the integration step.

AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and two review rounds. Round 2 returned CLEAN. No agents remain running for this step.

## M46.2 — 2026-12-20

Settings saves the stored default. Users and Manage links display the active count, effective limit and inheritance state. Only a count above the limit is marked over. A new session requires a fresh form. All three forms use a session-bound token. Missing, invalid and cross-session tokens are refused without changing saved values.

Linux Ruff and 250 focused control tests passed against disposable PostgreSQL. Verify the browser forms on the stand, including a count of three under a temporary override of two and after clearing it.

AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and two review rounds. Round 2 returned CLEAN. No agents remain running for this step.

## M46.3 — 2026-12-20

Both approved users and the owner receive the current active count and effective limit on personal link commands. A capacity refusal reports the admission check values and lets the user immediately free a slot.

Linux Ruff and 62 focused tests passed on disposable PostgreSQL. AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and one independent review round. The verdict was CLEAN. No agents remain running for this step.

## M46.4 — 2026-12-20

The dedicated scenario exercises real panel forms and fake Telegram. It checks existing links across a lowered override and a control restart, and confirms that the control process changed. Only the reserved local verification stack opts into the restart. Ordinary fleet tests skip this case before Docker access. The old environment input has been removed from the templates and deployment configuration.

Linux passed 803 infra tests and the dedicated reserved restart scenario. AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and two review rounds. Round 2 returned CLEAN. No agents remain running for this step.
