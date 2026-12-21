# M35 — step notes

## M35.1 — research checkpoint, 2026-12-20

The [qualification worksheet](../../../docs/research/m35-client-imports.md) separates documented import mechanisms from the real-device trials the owner requested. No app is qualified. The manual V2Box rule demonstrates address selection only. No client list, import success or AmneziaWG size ceiling was inferred. The M34 fallback remains in place.

AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and two review rounds. Round 2 returned CLEAN for the research and checklist. No agents remain running for this step. The checks covered local links, client coverage, field conditions, whitespace and claims against the cited source material. No device tests ran.

The step remains open. Record a separate result per app build, OS, transport and variant. Both imports and the routing tests must pass on Russian mobile data. Unknown results do not enable buttons.

## M35.3 — 2026-12-20

This local checkpoint covers device-independent browser delivery. Only a document navigation that explicitly accepts HTML at positive top preference gets the self-contained page. It offers the existing plain format through a relative URL. Explicit formats retain priority. A client or ambiguous request still gets the existing bytes. The browser response uses no-store and no-referrer.

M35.1 and M35.2 remain gated on device trials. There are no qualified apps and no app-specific buttons. Do not publish this partial branch. Linux Ruff and 138 focused tests passed. AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and two review rounds. Round 2 returned CLEAN. No agents remain running for this step.

## M35.6 — 2026-12-20

The device-independent stand test checks the actual response, follows the same-path link and compares bytes. Explicit archive retrieval still works. Revoked and unknown credentials have matching empty denials. Each response must omit Set-Cookie. All five delivery cases passed on the Linux stand.

AI Kit used Codex CLI model `gpt-6.2-astra` for the implementer and two review rounds. Round 2 returned CLEAN for this scope. No agents remain running for this step. No phone trial ran. M35.4 has no app-specific variant to offer yet. M35.5 still needs measured limits and M35.6 still needs the import and failed-refresh walk. Keep M35 open.

## M35 release qualification, 2026-12-21

AIKit 0.11.0 verified and reviewed the integrated candidate. The strict run proved both default-off regressions against the previous page, then passed all four gates on the corrected candidate. Control passed 1,808 tests, edge passed 1,350 tests, infra passed 837 tests and the main E2E suite passed 281 tests. The isolated health and private subscription walks each passed. The project still records skips for unsupported configurations and optional tools, including missing `awg-quick` upstream validation.

The follow-up to lab feedback only changed the operator lookup wording and its regression. The controller proved the new lookup assertion against the predecessor and verified the correction with 51 routing control tests and the directly affected E2E case. Review returned CLEAN. The rest of the strict candidate evidence applies to unchanged behavior.

Migration `0026_device_bypass` preserved the populated test database and left bypass off on existing listeners. The ordinary subscription and archives remain available. On control-plane refresh the explicit rules URL falls back to plain for a listener with bypass off. A delivery host gets the corresponding snapshot through its existing apply workflow.

Physical V2Box imports, app refresh or recovery, Russian mobile-data behavior and measured AmneziaWG limits remain field follow-ups. No production rollout was performed.

Independent lab acceptance passed all five items in round 3. The first round exposed a disposable browser-origin issue. The second exposed ambiguity in the entry lookup. The accepted version explains the lookup scope and the device refusal behavior. [Lab verdict](acceptance-verdict.md)
