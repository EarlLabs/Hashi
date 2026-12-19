# 0002 — The in-tunnel check runs in a separate prober container
Status: accepted · 2026-12-14 · the owner's choice (M43, Q-2)

Context: M43's inside-level check connects to each node as a real client of each
enabled transport (Reality through Xray, AmneziaWG through amneziawg-go), fetches a
URL through the tunnel and checks the exit address. Those clients need binaries the
control image does not have, and a WireGuard-family client needs NET_ADMIN and
/dev/net/tun. There were two places to run them: inside the control container, or in a
container of their own on the panel host.

Decision: a separate prober container on the panel host runs Xray and amneziawg-go. The
control plane drives it over the local docker network and reads back the result and the
exit address. The control container gets no NET_ADMIN and no client binaries. Rule HW-26.

Rejected: putting the clients in the control image. The control plane holds the secret
key, every node's SSH key and every user's token. Giving it NET_ADMIN and two network
daemons widens what one bug in a client could reach to all of that.

Consequence: one more container and one more pinned image on the panel host, and adding
a dependency there is an architect decision. A new transport that is checked inside the
tunnel needs its client in the prober image as well as its package under
`edge/transports/`. The probe credential has to reach the prober, so the channel between
the control plane and the prober carries a credential and stays on the local docker
network, publishing nothing.
