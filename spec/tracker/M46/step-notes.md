# M46 — step notes

## M46.1 — 2026-12-20

Migration 0019 stores the initial default of 15 in row 1 of link_defaults. Previous environment values no longer apply. Overrides and existing links stay unchanged. Use `links.default_limit(session)` and `links.set_limit` in the panel. The API's `link_limit` is the nullable override. Use `effective_link_limit` for capacity.

Link admission holds the user row and reads the inherited value under a shared lock. Missing settings refuse creation. A bot refusal releases only the corresponding cooldown reservation. The earlier HW-13 assertion assumed a default of five. It now fills the available slots and requires the next request to return 409.

The first Linux control gate had 1,567 passes, two skips and the HW-13 failure. Linux Ruff and all 75 affected PostgreSQL tests passed after correction. The integrated gate remains for final verification. Retire deployment settings and update the runbook in the integration step.

AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and two review rounds. Round 2 returned CLEAN. No agents remain running for this step.
