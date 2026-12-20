# M44 — carry-over

## M44.1

- Medium, round 10, resolved in round 11. The Users table now measures each subscriber against eligible transports only.
- Medium, rounds 13–14. The service distinguishes an unreadable stored subscription token after an ownership commit from a transient failure. The panel's error renderer can still reload that token and hide the recovery message. In the ownership panel step, exercise the actual POST with an unreadable synthetic token and restrict the dialog query to the fields it needs.
- Low, round 14. A subscriber named `everyone` and the public assignment can have identical audit labels. Distinguish the kind of assignment when reconciling ownership in the panel.
