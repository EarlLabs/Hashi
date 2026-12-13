# M43 — carry-over
Non-blocking findings left open, with the reason each was left. Read them as
BACKGROUND: they tell you what is known-wrong so you do not mistake it for the
intended design. Do not fix them as part of another step.

## M43.1 (stopped at the round cap; round 3's fixes are unreviewed)
- **High, open at the cap (fix applied in 2dd4906, d6ca797, 7f4461e, unreviewed):** comments stating what another module or channel does. Rounds 1–3 each found more of them; round 3 also found two false statements (that the prober is the only container with NET_ADMIN, and that it shares its network only with control). The owner, or a fresh review, should confirm the round 3 rewrite.
- **Medium (security-shaped):** the prober has no auth and sits on the compose DEFAULT network, so db, caddy and telegram-bot-egress could ask it to fetch any URL through a tunnel carrying the probe credential (SSRF inside the compose network). An own network shared only with `control` was tried, and left out because it touches the e2e overlay. ADR 0002 accepts a local channel, but it did not consider who else shares that network.
- **Low:** `prober_timeout` defaults to 90 s; the AmneziaWG worst case is about 105 s. An overrun reads as UNKNOWN, which is fail-safe.
- **Low:** `judge_hop` compares the node's handshake epoch with the panel host's clock, so clock skew shifts the threshold.
- **Low:** rx and tx are summed for "bytes moving", so a one-way hop is caught only later, by handshake age.
- **Low:** a pool that fills its tunnel network leaves the probe unplaced, under the same `NOT_PLACED` reason; "apply this node" cannot fix that.
- **Low:** port 8081 is written in three places in compose; `apk add python3` is not pinned to a version.
- **Unverified on real hardware:** a real Reality/XHTTP tunnel through the prober, and a real AWG tunnel to a peer. The image was built once: Xray 26.11.9 was present, and `awg-quick up` worked with the `/run` tmpfs. The stand scenarios (M43.5) are the first real test.
