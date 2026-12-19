# 0003 — Alerts leave through a second egress, through a different leaf
Status: accepted · 2026-12-14 · the owner's choice (M43, Q-8)

Context: the bot's only way to Telegram is its egress tunnel through one leaf (M40). It
died with the UDP block of 2026-11-19, and a down leaf could be the very leaf carrying
it, so the alert about a dead leaf would die with that leaf. The options were:
- keep that one egress;
- add a second egress through another leaf, with failover;
- send directly from the Russian panel host when the egress is down;
- send through the entry's own tunnel.

Decision: alerts get a second egress, through a different leaf from the bot's own egress,
or through the entry's XHTTP route. The bot sends each alert through its own egress
first, and through the second one when the first fails. The panel says "not delivered"
only when both fail (rule HW-30). The bot is the sender because it alone holds the bot
token and the first egress. The watch records the alert, and the bot picks it up.

Rejected: a single egress, because it fails with the leaf it goes through. Sending in
the clear from the panel host undoes what M40 exists for.

Consequence: two leaves (or a leaf and the entry's route) must fail together before an
alert is lost, and even then the panel says so. The second egress is another way out
that must be configured and kept alive. If it is set to go through the same leaf as the
first, it buys nothing. A failed send is retried on later passes with the node's latest
state only (rule HW-32).
