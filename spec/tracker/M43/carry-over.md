# M43 — carry-over
Non-blocking findings left open, with the reason each was left. Read them as
BACKGROUND: they tell you what is known-wrong so you do not mistake it for the
intended design. Do not fix them as part of another step.

## M43.1 (stopped at the 3-round cap; an extra round 4, asked for by the owner on 2026-12-14, came back CLEAN)
- **Closed in round 4:** the comment-rule High that was open at the cap (the round 3 fixes 2dd4906, d6ca797 and 7f4461e were verified).
- **Medium (security-shaped):** the prober has no auth and sits on the compose DEFAULT network, so db, caddy and telegram-bot-egress could ask it to fetch any URL through a tunnel carrying the probe credential (SSRF inside the compose network). An own network shared only with `control` was tried, and left out because it touches the e2e overlay. ADR 0002 accepts a local channel, but it did not consider who else shares that network.
- **Low:** `prober_timeout` defaults to 90 s; the AmneziaWG worst case is about 105 s. An overrun reads as UNKNOWN, which is fail-safe.
- **Low:** `judge_hop` compares the node's handshake epoch with the panel host's clock, so clock skew shifts the threshold.
- **Low:** rx and tx are summed for "bytes moving", so a one-way hop is caught only later, by handshake age.
- **Low:** a pool that fills its tunnel network leaves the probe unplaced, under the same `NOT_PLACED` reason; "apply this node" cannot fix that.
- **Low:** port 8081 is written in three places in compose; `apk add python3` is not pinned to a version.
- **Unverified on real hardware:** a real Reality/XHTTP tunnel through the prober, and a real AWG tunnel to a peer. The image was built once: Xray 26.11.9 was present, and `awg-quick up` worked with the `/run` tmpfs. The stand scenarios (M43.5) are the first real test.
- **Medium (round 4):** `edge/health/reach.py:10-11` says `read_hop` returns `None` when SSH is down; it actually raises `NodeUnreachable` (the one caller catches it). The docstring is false; the code is right.
- **Medium (round 4):** more of the comment class: `edge/transports/amneziawg/hop.py:16`, `edge/health/reach.py:11-12, :16`, `edge/registry.py:550` describe what the caller or another module does.
- **Low (round 4):** the compose prober comment still says "as `telegram-bot-egress` does" and "could not be tried here"; `vless_xhttp/handshake.py:6` defines itself by comparison with Reality; the prober returns 500, not the documented 503, for a missing xray binary or a failed temp-dir write (the control side treats all non-200 the same).

## M43.5

- Medium from review round 3. The empty-stand scenario lists twelve HW IDs in its docstring. Its collected test name does not contain them. The repository's Python convention in `aikit.yml` uses docstrings for hyphenated IDs. Keep this distinction visible for tools that inspect collected names only.

## HW-30 restart follow-up

Resolved the round 3 Low documentation finding. [Restart notes](alert-restart.md) identify the shared proxy default and separate it from deployment.
