# M44 — carry-over

## M44.1

- Medium, round 10, resolved in round 11. The Users table now measures each subscriber against eligible transports only.
- Medium, rounds 13–14. The service distinguishes an unreadable stored subscription token after an ownership commit from a transient failure. The panel's error renderer can still reload that token and hide the recovery message. In the ownership panel step, exercise the actual POST with an unreadable synthetic token and restrict the dialog query to the fields it needs.
- Low, round 14. A subscriber named `everyone` and the public assignment can have identical audit labels. Distinguish the kind of assignment when reconciling ownership in the panel.

## M44.4

- Closed both M44.1 follow-ups. An unreadable subscription can no longer hide the ownership recovery dialog or prevent Nodes from reopening. Audit entries distinguish an assignment to a subscriber named `everyone` from publication.
- Resolved during review. The panel regression refreshes subscriptions after each ownership change and checks the shared exit. Removal and ownership dialogs for incomplete hops identify the surviving hosts, including the listener that will be removed when only the entry remains.

## M44.5

- Resolved during review. Storage is isolated by node. The privacy check covers the bare observer address and audit changes. The single ordered scenario stops on a failed phase. The outage action takes its interface name from placement.

## M44.6

No open Medium or Low findings. The real-client stand now covers old links, successful checks after an outage, occupied ports and two launches that both pass the port precheck.
