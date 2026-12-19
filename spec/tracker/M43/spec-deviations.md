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

## M43.3
- No approved behavior changed. The isolated stand uses a fixed relay to fake Telegram on the second leaf. This verifies failover without requiring a production Xray configuration. HW-32's acknowledgement-loss caveat still applies.

## M43.4
- No approved behavior changed. The sender configuration flag distinguishes a configured bot before startup from an installation without a bot. A queued first attempt, a failed delivery and the apply prompt have separate panel tests.

## M43.5
- No approved behavior changed. The stand uses an isolated measurement address for its Xray and AmneziaWG checks. A failed hop takes precedence over its accompanying failed fetch in the down message.

## Reconciliation after sync

- Q-11. The milestone text from December 13 mentions ping. The accepted December 14 ADR 0001 and approved W-1 define plain checks as TCP plus the handshake. The orchestrator follows the later decision. There is no separate ICMP check and UDP-only transports report the TCP port check as unknown. They still have the real inside check.
- Q-12. The cut-hop acceptance criterion explicitly requires an alert about the hop even when both ports answer. The hop takes priority over a simultaneous inside fetch failure for this reason.
