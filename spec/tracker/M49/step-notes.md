# M49 — step notes

## Independent acceptance · round 4 · 2026-12-20

The owner authorized one additional round. The [independent verdict](acceptance-verdict.md) passed all seven checklist items on the disposable stand, including the phone layout after Reset and the folded backup guidance. A listener label can sit away from its line on a phone when both legs terminate at the same leaf. The walk confirmed saved hop configuration, scoped links, draft node registration and protocol enablement. Physical handset operation, remote application and delivery to a client remain owner checks.

The final Linux zone test archive matches the candidate's product source and tests. The earlier Linux E2E run passed 278 general cases and the separate health and private-node scenarios. Its later panel-only changes were covered by the final acceptance walk and eight backup overview E2E tests. The full suite was not repeated.

The PR targets `main`. A read-only merge preview found conflicts in the user and link-limit code and related tests. Integration and its verification remain pending. The M48 branch and its PR were not changed.

## AIKit 0.11.0 handoff · 2026-12-20

The approved prototype and the panel implementation are checkpointed at
`dd43870`. The existing M49 spec freeze remains active. Round 3 reached the
configured acceptance cap with a blocked verdict. The two visual findings
were corrected and retested locally before the checkpoint. An independent
acceptance pass on the corrected candidate and the final spec and release
gates remain pending. Keep the existing evidence under `.acceptance/M49/`.

The Python controller starts at the first numbered step for a new milestone
run. Continue from this checkpoint with a scoped standalone controller task
if further implementation is needed. The next acceptance round needs an
owner decision because the existing cap has been reached.

## Current owner approval · 2026-12-20

The owner explicitly approved **only the [final clickable prototype](../../../docs/design/m49-approved/index.html)** for implementation. This snapshot includes its own styles, fonts and scripts. Use it as the visual and interaction reference for M49, including work already drafted. Compare the panel to this snapshot before accepting it.

The approved version keeps the existing tabs, shows the interactive topology on Overview and puts the selected node’s details below it. On hover, a node shows its name, provider, country, health and a timestamp-only Latest check row. User access supports all public nodes plus selected private nodes. Client routes and presence in this prototype use sample reports.

## Implementation against the approved prototype · 2026-12-20

The local panel at `/panel/` now renders Overview from fleet records. The header, map toolbar, canvas and legend match the approved desktop and phone dimensions. Browser checks covered all nine tabs, selecting nodes and legs, hover details, dragging, zoom, fit, reset and navigation between a node profile and the map. All 20 approved prototype files matched the reviewed snapshot byte for byte.

Users can select all public nodes, individual public nodes and additional private nodes. A link can inherit the user's access or narrow it to a selection. On the local stand, a phone-sized browser saved and reloaded these settings, and copying an issued link returned its configuration. The default link limit also persisted across reloads. Presence and reported routes display their unavailable state when there are no reports.

The node form now carries role and access through registration. A phone-sized browser created a private Entry without hops, reopened it, confirmed a change to public and selected it on the map. Selecting a draft hop by keyboard opened a review with both endpoints and the old and new ports. The confirmed port persisted after reload. Integration, independent review and visual comparison of the remaining dialogs are in progress. Production deployment and milestone closure are pending.

### Acceptance follow-up

The map renders every enabled listener, including direct listeners on private leaves. Direct lines run around entry icons, and mobile hop lines start below the source address. Configured grants are visible on draft profiles, while issued-link counts reflect serving eligibility. Backup and fleet explanations are under Fleet totals. A backup warning still shows its headline.

The third independent walk confirmed the desktop direct path and the mobile removal of the instruction overlay. It flagged an AWG line over the entry address and an expanded backup explanation. Both were corrected after that walk. The local browser retest at 1360 and 390 pixels verified line clearance and that the private listener selection survives reload. Milestone closure still requires a passing independent verdict on the corrected candidate.

Linux passed all three unit and integration test zones: 1,726 control, 1,312 edge and 834 infrastructure tests. The general disposable stand passed 278 end-to-end tests, and the separate health and private-node stands each passed their scenario. The final browser retest covered the later visual corrections.

## M49.1 — design submitted for owner review, 2026-12-20

The original wireframes were submitted at `fd7782f`. The [screen inventory](../../../docs/design/m49.md) covers the existing panel actions. The proposed map uses Jinja2, SVG, HTMX and an equivalent list. Keep a distinct selection for each node and each leg. The target and transport choices depend on support from M47. M46 supplies default limits.

The design documents passed two AI Kit review rounds with round 2 CLEAN. The implementer and reviewers used Codex CLI model `gpt-6.2-astra`. No agents remain running for this step. Playwright Chromium checked the local illustration offline at widths 320, 390, 768, 1024, 1280 and 1440. No horizontal overflow, broken fragment destinations, duplicate IDs, scripts or external links were found. No panel code changed.

The earlier request to finish the open milestones was incorrectly recorded as design approval. The owner rejected the wireframes in `fd7782f`.

The AIKit 0.10 freeze covers `spec/c4` and `spec/decisions`. Both matched draft commit `ae9caf0` when the legacy lock was upgraded. The verified token is `5ef42d5f3ffac5b0f1b1ba5b160af928fef39c9a01c59ced4b201e883eca4079`.

## Integration on current main

The original acceptance applies to the approved fleet panel. AIKit reviewed the integration with the released M46 link limits and M48 on main. The integrated candidate passed the full verification gate. Revision 0019 remains byte-identical to main and the new panel revisions end at 0024. The panel handles a missing default link limit with an operator alert and a checked regression for both opening and submitting the form. Field checks remain pending.
