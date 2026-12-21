# Let the user choose device routing at import

M34 routes selected destinations from the entry. On the owner’s phone, services still recognised the entry’s data-centre address or the leaf’s foreign address as a VPN. A hand-added domain rule demonstrated that those services accepted the mobile address.

On 2026-12-13 the owner chose a browser page on the existing bearer link. Ordinary refresh keeps the plain list. Direct traffic exposes the user’s address to destinations and travels outside the tunnel through the ISP. The operator enables bypass separately for each user-facing listener, initially off. The user must then choose rules explicitly.

## M35 decision on 2026-12-21

Start with [V2Box subscriptions](https://v2box.app/developers/subscriptions) for Reality and XHTTP. The vendor documents an array of full Xray configurations. The owner’s earlier manual test supports the choice of app but establishes only the effect of a manually entered rule. Physical import and refresh remain unverified.

Use stable plain and with-rules URLs on the same bearer path. Keep M34’s always-direct, never-direct and source lists shared between server and device. Keep existing formats for other clients and AmneziaWG. With no measured usable AllowedIPs size, point users to [AmneziaVPN split tunnelling](https://docs.amnezia.org/documentation/instructions/vpn-split-tunneling/) for manual setup.

The owner permits closure and merge after lab acceptance and the usual project checks. Device trials remain follow-up evidence. Hashi keeps a plain recovery option available. Whether a client preserves connectivity after a bad update requires observation on that build.

## Lab checks for the [four scenarios](../c4/routing-rules.c4)

For RR-8, the [operator lookup](../../control/app/templates/panel/routing_lookup.html#L7-L10) previews how the entry’s lists classify a destination. On listeners with device bypass enabled, V2Box “With rules” refuses non-public and reserved IP addresses even when the preview says “direct”. The [lookup regression](../../tests/control/test_listed_sites_leave_from_the_entry.py#L709-L718) checks that the notice appears alongside an always-direct result.

| Approved conditions | Implementation | Test evidence |
| --- | --- | --- |
| RR-1, RR-4 · Show “With rules” and the address warning only when an eligible listener on this link and host has bypass enabled | [Choice filtering](../../control/app/services/subscriptions.py#L324), [subscription page](../../control/app/api/delivery.py#L132), [mirror page](../../control/app/services/delivery.py#L369) | [No eligible listeners, all off and mixed settings](../../tests/control/test_browser_subscription.py#L43-L76), [restricted links and mirror choices before and after applying changes](../../tests/control/test_an_apply_hands_a_node_the_subscriptions_it_serves.py#L637-L756) |
| RR-1 to RR-6 · Browser choices, ordinary refresh, refusal and privacy | [Delivery endpoint](../../control/app/api/delivery.py), [selection URLs](../../control/app/services/subscriptions.py) | [Browser signals and empty lists](../../tests/control/test_browser_subscription.py), [same-token downloads and refresh](../../tests/e2e/control/test_the_same_token_serves_two_shapes.py), [delivery host and logs](../../tests/e2e/infra/test_a_delivery_host_serves_a_subscription_and_logs_nothing.py) |
| RR-7, RR-9, RR-11 · Defaults, listener isolation and plain recovery | [Listener settings](../../control/app/services/nodes.py), [node snapshots](../../control/app/services/delivery.py) | [Migration defaults](../../tests/control/test_migrations.py), [switch, refresh and node apply](../../tests/control/test_an_apply_hands_a_node_the_subscriptions_it_serves.py) |
| RR-8 to RR-10 · Shared lists, precedence and observed exits in the lab | [List preparation](../../control/app/services/routing.py), [device profiles](../../edge/device_routing.py) | [Reality and XHTTP profiles](../../tests/edge/test_device_routing.py), [server and device routing with local destinations](../../tests/edge/test_listed_sites_leave_from_the_entry.py) |
| RR-12 · Existing AmneziaWG files | [Client file](../../edge/transports/amneziawg/client.j2) | [Transport eligibility](../../tests/edge/test_device_routing.py), [AllowedIPs coverage](../../tests/edge/test_a_users_ipv6_never_leaves_by_their_own_connection.py) |
