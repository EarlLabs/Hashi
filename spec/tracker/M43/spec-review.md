# M43 — spec review

The draft is `10637cd`. The final diagrams and capture are in `fe35d8d` from 2026-12-20. Run `git diff 10637cd..fe35d8d -- spec/c4 spec/contract/openapi.json spec/decisions` and open the diagrams with `npx -y likec4@1.61.1 start spec/c4`. Both project review gates are automatic.

## Changed against the draft

- W-1 distinguishes unavailable readings from failures. ADR 0001 defines the plain check as a TCP connection and protocol handshake. There is no separate ICMP ping. A UDP-only endpoint has no TCP result and still gets the inside check. Hop state is measured through SSH and recorded at the inside level.
- W-2 retains the agreed probe credential lifecycle.
- W-3 makes startup and missing observations explicit. Initial health needs the success threshold. A pass of only unknown readings leaves both streaks untouched. Leaving the watched states clears health and pending alerts silently.
- W-4 names the hop when the same outage breaks the hop and the tunnel fetch. This ordering satisfies the cut-hop scenario. The watch chooses the diagnosis before queuing it. Telegram acknowledgement marks delivery. Failed attempts retry the latest state. An accepted send with a lost acknowledgement can still duplicate a message under HW-32.
- W-5 distinguishes first delivery pending, missing sender and failed attempt. Missing probe placement has a separate apply prompt.
- The system diagram now locates the watch and the second alert egress. There are no new endpoints, rule IDs or decisions. Regenerating the 76-path contract left it unchanged.

## Warnings and open questions

The independent [final check](spec-check.txt) passed five scenarios, 59 steps and 32 rules. Of 94 warnings, 92 concern operations without a scenario. The entry and leaf containers lack path metadata. The reconciliation in [spec deviations](spec-deviations.md) records why the later plain-check decision and the cut-hop criterion resolve Q-11 and Q-12. Neither overrides an owner decision.
