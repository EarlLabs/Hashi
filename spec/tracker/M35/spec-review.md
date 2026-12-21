# M35 — final spec review

Compared the shipped Reality/TCP and XHTTP subscription behavior with approved draft `ab3583c`. Twelve approved rules remain. The contract lists the explicit V2Box formats and per-listener bypass control. The diagrams, ADR and regression references explain default-off, the same-token plain fallback and the distinction between the server-side entry preview and device refusal. [ADR 0008](../../decisions/0008-device-routing-by-explicit-import.md)

The final mechanical check passed, with 31 scenarios, 272 steps and 97 cited rules. It reports 82 warnings, comprising existing coverage and container metadata warnings and the two open field questions. No M35 implementation deviation remains. [Final check](spec-check.txt)

The owner authorized lab closure before physical-device trials. Q-11 and Q-12 stay open for that work. [M35](../../milestones/done/M35.md)
