# M43 — spec deviations
Where the code had to differ from the approved scenarios, and why. Read once,
by the spec sync after the last step. Not a licence to build something else.

## M43.1
- None from the scenarios. These are interpretations the spec left open:
  - HOP is reported at the INSIDE level (it is protocol state, not the address answering).
  - The plain level's "address pings" is a TCP connect only, with no ICMP: the control container has no raw socket.
  - UDP-only transports (amneziawg, wireguard) get PORT = UNKNOWN (`not-a-tcp-port`).
  - HW-22's persistence of results moves to M43.2, with the node state.

## M43.2
- None from the scenarios. These are interpretations the spec left open:
  - Going from unknown to up needs the up threshold.
  - A pass where every result is UNKNOWN moves neither streak.
  - Alerts are one row per change; delivery collapses them.
  - Unwatching a node deletes its undelivered alerts.
