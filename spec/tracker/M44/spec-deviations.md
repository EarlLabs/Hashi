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

## M44.6

Subscription URIs retain their existing display labels. They now include `hashi_node`, `hashi_transport` and `hashi_via` for selecting an exit, transport and path without parsing display text. A shared entry can be selected by its name. The new connect command serves a foreground loopback SOCKS proxy. The existing Mac tunnel commands remain available. No new endpoint or change to the approved access rules.

## Source inspection and acceptance scope

A search across the entire change **does find numeric addresses and ports**. The all-files wording of the grep criterion has two exceptions. The Mac proxy binds to IPv4 loopback so it cannot offer an unauthenticated service to the LAN. The disposable stand contains fixture networks, endpoints and expected observer addresses. The latter give the traffic tests an independent value to compare with the observed exit. Neither determines a fleet destination.

For deployed paths the inspection traced the remote addresses to node records, per-hop source addresses to the selected tunnel and the listener to placement. The client refreshes those values from the subscription. The operator supplies the local connect port and observer. The OS assigns temporary check ports. Neither a real node nor an observer service is selected by a literal in the client. The privacy inspection found configuration and local diagnostic results, with no new history linking a subscriber's activity to a destination. Its log and audit checks are bounded to the exercised behavior.
