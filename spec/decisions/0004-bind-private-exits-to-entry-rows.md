# 0004 — Bind private exits to individual entry routes

Proposed for M44.

An entry-wide exit sends every user to the same leaf. Replacing it with a private leaf would let ordinary users send traffic through another user’s node.

Keep the shared hop. Give each private hop a dedicated user-facing entry row, routing table and source address. Use the private node’s ownership record when issuing credentials for its direct and entry rows. Subscription rendering and the next host apply both consume those grants.

Each private path needs a placed listener and isolated routing configuration. If its hop fails, traffic on that path stops while the shared path continues through its existing leaf.

Under delegated implementation discretion, publishing the far node keeps its serving path available. All active users gain both routes on refresh. Restricting the node again withdraws both routes from other users, with host revocation on the next apply. Across both changes the entry row and hop stay dedicated and the ordinary shared exit keeps its original hop.
