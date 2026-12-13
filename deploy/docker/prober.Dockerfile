# WHAT: the prober image — the in-tunnel client of the node health watch (M43.1, ADR 0002).
# WHY:  ADR 0002. The Xray and AmneziaWG clients run in a container of their own, so a bug
#       in either reaches this container and what it holds, which is no secret key, no SSH
#       key and no token.
# HOW:  the base IS the fleet's pinned AmneziaWG image (edge/bootstrap/node_stack.py
#       AMNEZIAWG_IMAGE), so ``awg-quick``, ``ip`` and the userspace daemon are the ones the
#       nodes run. The Xray binary is copied out of the fleet's pinned Xray image
#       (XRAY_IMAGE) rather than downloaded, so both versions are the ones already in use and
#       tests/infra holds them equal. The service itself is deploy/prober/prober.py, standard
#       library only: Python is the one package added, and it carries no dependency of ours.

FROM docker.io/amneziavpn/amneziawg-go:3.0.3

COPY --from=ghcr.io/xtls/xray-core:26.11.9 /usr/local/bin/xray /usr/local/bin/xray

RUN apk add --no-cache python3

COPY deploy/prober/prober.py /opt/prober/prober.py

# Root, because bringing a tunnel interface up is the whole job; the compose service drops
# every capability but NET_ADMIN. Nothing here listens outside the compose network.
ENTRYPOINT ["python3", "/opt/prober/prober.py"]
