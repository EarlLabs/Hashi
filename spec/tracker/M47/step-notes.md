# M47 — step notes

## M47.1 — 2026-12-20

Resolve the transport profile with the registry before calling `render_tcp_hop`. Discovery reads the filesystem. The renderer takes the resolved profile, the selected pair, placed leaf parameters and machine UUID text. It returns entry and leaf JSON in that order. Existing AmneziaWG bindings still use `render_hop`. Keep the machine identity separate from user credentials.

The leaf applies the existing DNS-aware refusal policy before public egress. Tests compare both rendered variants with the corresponding server routing policy and prohibit filesystem reads during rendering. Linux passed 1,336 edge tests including Xray validation of both ends for both TCP transports. Three AmneziaWG checks skipped because awg-quick was unavailable. Traffic checks belong to the stand step.

AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and three independent review rounds. Round 3 returned CLEAN. No agents remain running for this step.

## M47.2 — 2026-12-20

Migration 0020 follows the reviewed M46 schema 0019. Its nullable encrypted identity belongs to the TCP pair. Existing AmneziaWG rows and bindings are preserved. Compare parsed IPs and normalized names when validating endpoints. The panel defaults new hops to XHTTP with Reality. Both transports expose the leaf listener settings and a hint for multiple names.

M47.3 must replace the temporary TCP refusals in exit_through_hop, routes_for_entry and render_end, then update the mixed-pair tests. Keep _awg_routes for kernel routing only. Resolve the paired leaf and pass nodes.render_params(leaf) and the machine UUID through the pure renderer. Use the persisted leaf config_name. Select each listener's exact hop, including private routes. Never fall back to another hop or the entry.

Linux Ruff and 292 affected control tests passed against disposable PostgreSQL. AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and three independent review rounds. Round 3 returned CLEAN. No agents remain running for this step.

## M47.3 — 2026-12-20

Use the exact binding for each shared or private listener. The entry renderer places refusals and configured direct routes before the selected hop. Reapplying with a missing or nonreciprocal dedicated TCP peer removes that listener's credentials and routes it to a blackhole while preserving the healthy sibling. The M43 check uses the listener's tunnel fetch and observed exit address. Unavailable evidence stays unknown.

The stand must prove each exit, direct exceptions, isolation when one path fails and the result of reapplying. Check both shared TCP with dedicated AmneziaWG and the reverse. Linux passed 88 focused control tests and 1,338 edge tests with three awg-quick skips. AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and two review rounds. Round 2 returned CLEAN. No agents remain running for this step.

## M47.4 — 2026-12-20

The [operator checklist](../../../docs/deploy/m47-field-check.md) keeps real-host testing and cutover pending. Record comparable throughput, connection setup time and leaf CPU. The owner chooses the target and timing. Require a separate owner instruction to retire the previous hop after confirming the owner's devices use the intended exit.

No measurements or operations ran. The documentation checkpoint passed whitespace checks. AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and two review rounds. Round 2 returned CLEAN for the checklist. No agents remain running for this step. M47.4 remains open.

## M47.5 — 2026-12-20

Run [the isolated replay](../../../scripts/acceptance/tcp-hops.sh) with the [stand instructions](../../../.e2e/private-stand.md). Both TCP profiles ran once as shared and once as dedicated, each with a fresh disposable lease. In the healthy, cut and recovered phases both users exercised Reality and XHTTP on their shared path. The assigned user also exercised the dedicated listener. Each check required the expected exit or observer silence, direct routing at the entry and refusal of a non-public destination. The healthy sibling had to retain its passing health observation.

All four Docker Desktop replays passed with the registry correction in the control image. The test uses real Xray and disposable process and Compose fixtures. It does not establish real host performance. Linux passed 806 infra tests. AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and four review rounds. Round 4 returned CLEAN. No agents remain running for this step. See [the registry correction](registry-check.md) for the separate integration review.

## Integration after M49 · 2026-12-20

Ran the M47 baseline in this checkout using the current checkout's AIKit check mapping. PostgreSQL and renderer tests passed 34 cases, with two upstream-binary checks initially skipped. A second run of all 26 edge cases with the pinned Xray binary passed in an isolated Linux container.

The two candidates use Alembic revision `0020` for different schema changes. The integration rehearsal places M47's TCP hop identity migration after `0024_panel_placement` as `0025_hop_machine_identity`. An isolated PostgreSQL run confirmed a single head, upgrade from M49, downgrade with no stored TCP identities, and re-upgrade. Use this sequence when building the integrated candidate and verify the combined panel and hop scenarios before field acceptance. The production cut-over still requires the owner's choice of leaf and time.

## Integration after the fleet panel

AIKit independently reviewed the combined M47 and M49 source after fresh verification. The existing migration chain through 0024 was preserved and the TCP hop identity migration follows it. Regression coverage includes the active AmneziaWG route during TCP preparation, invalid TCP identities, direct routing on a dedicated-only entry, and node-material rotation on both ends of a TCP hop. Shared TCP rendering uses transport-independent endpoint validation. The four isolated TCP scenarios passed for Reality and XHTTP, with shared and dedicated bindings. A final panel wording follow-up passed fresh control and routing-screen checks. The wording follow-up did not change traffic behavior. Live measurements and the owner’s decision on the timing and target of any field cut-over remain pending.
