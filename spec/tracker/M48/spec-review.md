# M48 — spec review

Compare draft `a5a889d` with sync `390dbca` using `git diff a5a889d..390dbca -- spec/c4 spec/decisions spec/contract/openapi.json`. Both project review gates are automatic.

## Delivered behavior

The public listener is optional. When enabled it requires a current device identity for each new panel connection. An empty set denies everyone. Disabling TLS tickets for this Caddy instance adds a full handshake for new subscription connections. They still require no device certificate and receive the same content. Established connections can finish.

The device tool creates a protected export. The owner transfers it. Interrupted updates remain pending until recovery confirms both saved and running state. The diagram and ADR record the tool location and handshake tradeoff.

The [final spec check](spec-check.txt) passed 15 scenarios, 125 steps and 57 cited rules with 94 warnings unchanged from draft. There are no open questions. Regenerating the 77-path contract produced no change.

## Acceptance pending

The [stand checks](../../../tests/e2e/infra/panel-device-acceptance.md) passed with direct Caddy and shared Xray. See [step notes](step-notes.md) for coverage. No public activation or field operation ran. Follow the [device guide](../../../docs/deploy/device-certificates.md) for the owner's Mac and iPhone walk. Confirm physical imports, mobile login and a saved limit, denial before HTTP on a third device, selective revocation on fresh connections, continued Mac access and unaffected subscriptions. Keep M48 open until that evidence exists.
