# M44 — spec deviations

## M44.1

No behavior changed against the approved scenarios. The pre-existing ownership migration numbered 0014 on the feature branch becomes 0017 after M43. ADR 0004 records the decision to preserve a dedicated route upon publication.

## M44.2

No deviations. The routing guard remains installed when a dedicated interface stops.

## M44.3

The request for a dedicated hop must be explicit to preserve existing shared-hop semantics. The existing hop request now accepts `dedicated`, `template_id` and `listener_port`. Regenerate the API contract at sync. There is no new endpoint or change to the approved access rules.

## M44.4

No deviations. The panel retains the dedicated entry path on publication per ADR 0004.

## M44.5

No deviations. The stand uses isolated networks and synthetic management hosts. It proves the subscription, credentials and exit behavior on that stand only.
