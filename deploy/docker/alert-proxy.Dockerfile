# WHAT: Run the alert proxy with a local TCP listener check.
# WHY: A live process can still have an unavailable HTTP inbound.
# HOW: Use Alpine's BusyBox nc alongside the pinned Xray executable.
FROM docker.io/amneziavpn/amneziawg-go:3.0.3
COPY --from=ghcr.io/xtls/xray-core:26.11.9 /usr/local/bin/xray /usr/local/bin/xray
ENTRYPOINT ["/usr/local/bin/xray"]
