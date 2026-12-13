# 0001 — Node health is probed by the control plane, from the panel host, at two levels
Status: accepted · 2026-12-14 (the M43 draft, with the owner's answers)

Context: on 2026-12-13 `leaf-ams` was unreachable from Russia as a whole IP, and nobody
knew until the owner found it by hand. Every entry user was exiting through one
AmneziaWG flow that had been opened before the block. The other ways to watch a fleet
are an agent on each node that reports in, or an outside uptime service that probes
from somewhere abroad.

Decision: the control plane probes every node itself, on a schedule, from the panel
host. That host sits next to entry-ru, so it sees the leaves the way users' traffic
does. Each node gets two levels of check: plain (the port accepts TCP, and the
transport's handshake completes) and inside (a real tunnel through each enabled
transport, using a credential minted for the control plane, that fetches a known URL
and checks the exit address). The watch also reads the entry's hop and tries SSH. A
node is called down or up only after a configured run of consecutive results, and each
change of state is one Telegram message.

Rejected: an agent on each node breaks "the control plane dials the node, never the
reverse", and gives every node a channel back to the control plane. An outside uptime
service probes from the wrong place: abroad, a leaf blocked only from Russia looks
healthy. It would also give a third party the fleet's addresses. Plain checks alone
were rejected because on 2026-12-13 the ports answered while the tunnels died seconds
after connecting.

Consequence: the watch only sees what the panel host can reach. When the panel host
loses its own network, the whole fleet looks down from there, and the owner chose no
special case for that: one message per node (rule HW-29). When the control plane stops,
nothing alerts at all; the owner accepted that for this milestone (2026-12-14). The
inside check needs protocol clients next to the control plane (ADR 0002), and it needs
a credential on every node that no user holds and no subscription carries (rules HW-11
to HW-13). The alert leaves through two egresses so that a down leaf cannot silence it
(ADR 0003).
