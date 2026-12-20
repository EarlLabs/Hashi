# M49 — step notes

## M49.1 — design submitted for owner review, 2026-12-20

Open [the wireframes](../../../docs/design/m49.html) in a browser. The [screen inventory](../../../docs/design/m49.md) covers the existing panel actions. The proposed map uses Jinja2, SVG, HTMX and an equivalent list. Keep a distinct selection for each node and each leg. The target and transport choices depend on support from M47. M46 supplies default limits.

The design documents passed two AI Kit review rounds with round 2 CLEAN. The implementer and reviewers used Codex CLI model `gpt-6.2-astra`. No agents remain running for this step. Playwright Chromium checked the local illustration offline at widths 320, 390, 768, 1024, 1280 and 1440. No horizontal overflow, broken fragment destinations, duplicate IDs, scripts or external links were found. No panel code changed.

Owner approval of the wireframes remains open. Do not start the panel build until it is recorded.
