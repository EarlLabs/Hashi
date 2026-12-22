# M50 — spec draft
Ref: 9808c7a8a3d26ea238081be6847fcaae53f6ace0

Approved on 2026-12-22 by the orchestrator under the `auto` draft gate. The owner answered Q-13. The orchestrator settled Q-14 and Q-15. The draft check ended with RESULT: OK.

One scenario changed: PM1 in the [fleet map view](../../c4/panel-map.c4). [Decision 0010](../../decisions/0010-show-configured-access-on-the-map.md) records why the map shows configured access. No new endpoint.

- **PM-8:** `users` starts off on a fresh visit, and a refresh of the open map keeps it. Off, the map and its ordered list name nobody. On, one named icon per active user replaces Clients and its lines. Nodes and hops stay in place, and revoked users are absent. With no active users the map says "No active users". After a failed change the checkbox matches the map still shown.
- **PM-9:** a user's lines go to exactly the nodes whose details list them under "Access granted", including draft and private nodes. A user with no access has no lines.
- **PM-10:** the map says the lines are configured access, not routes or connections. No presence, device or traffic data.
- **PM-11:** selecting a user on the map or in the list makes their lines stand out and lists the nodes they may use.
- **PM-12:** names stay readable and the map usable with 50 users and on a phone. The ordered list offers the same users and access.

Node details keep naming users whatever the checkbox says (PM-2, the owner's answer to Q-13).
