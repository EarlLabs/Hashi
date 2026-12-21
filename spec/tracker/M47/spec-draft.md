# M47 — spec draft
Ref: 6fe47d1

The [four draft scenarios](../../c4/hop-transport.c4) use the existing hop form and creation operation. The automatic draft check passed with 11 rules awaiting tests and 92 warnings concerning existing operations and container metadata.

- HT-1 to HT-5 cover transport choice, preserving all existing AmneziaWG bindings, validating both endpoints, isolating machine credentials and pure paired rendering.
- HT-6 to HT-10 cover routing order, shared and dedicated exits, failure containment, health and disposable traffic checks.
- HT-11 requires comparative throughput, setup time and leaf CPU results plus explicit owner selection of the leaf and cutover time. The existing hop must stay intact. There is no authorization here to change the live fleet.

No open design questions. The hardware measurements, owner decision and deployment are separate from implementation.
