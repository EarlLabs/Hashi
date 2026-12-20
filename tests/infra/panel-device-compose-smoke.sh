#!/bin/bash
# Run from the checkout on a disposable Linux Docker daemon with the pinned image preloaded.
set -eu
: "${DISPOSABLE_PANEL_DAEMON:?set to yes on the disposable daemon host}"
[ "$DISPOSABLE_PANEL_DAEMON" = yes ]
unset COMPOSE_PROFILES FIXTURE_SUB FIXTURE_MAIL
umask 077
tmp=$(mktemp -d /tmp/panel-device-compose.XXXXXXXX)
project="mtls-$(basename "$tmp" | tr '[:upper:].' '[:lower:]-')"
export HASHI_PANEL_ISSUER_DIR="$tmp/issuer" HASHI_PANEL_POLICY_DIR="$tmp/policy"
export HASHI_PANEL_HOST=panel.example.test
export FIXTURE_CADDYFILE="$(pwd)/deploy/caddy/Caddyfile"
mkdir "$HASHI_PANEL_ISSUER_DIR" "$HASHI_PANEL_POLICY_DIR"
printf '%s\n' 'FIXTURE_SUB=sub.example.test' 'FIXTURE_MAIL=fixture@example.test' > "$tmp/fixture.env"
cat > "$tmp/compose.yml" <<'YAML'
services:
  caddy:
    image: caddy:2.8.4-alpine
    pull_policy: never
    environment:
      HASHI_PUBLIC_TLS: internal
      HASHI_PRIVATE_HOST: 127.0.0.2
      HASHI_PUBLIC_HOST: ${FIXTURE_SUB:?}
      HASHI_PRIVATE_PORT: "9443"
      CADDY_ACME_EMAIL: ${FIXTURE_MAIL:?}
    volumes:
      - ${FIXTURE_CADDYFILE:?}:/etc/caddy/Caddyfile:ro
  telegram-bot:
    image: caddy:2.8.4-alpine
    profiles: [telegram-bot]
    pull_policy: never
networks:
  default:
    internal: true
YAML
compose=(docker compose --env-file "$tmp/fixture.env" -p "$project" -f "$tmp/compose.yml")
overlay=("${compose[@]}" -f deploy/docker-compose.panel-mtls.yml)
cleanup() {
    "${overlay[@]}" down -v >/dev/null 2>&1
    rm -rf "$tmp"
}
trap cleanup EXIT
devices=(python3 deploy/caddy/panel_devices.py --state "$HASHI_PANEL_ISSUER_DIR"
    --policy "$HASHI_PANEL_POLICY_DIR" --hostname "$HASHI_PANEL_HOST")
export COMPOSE_PROJECT_NAME="$project"
"${compose[@]}" up -d
for i in $(seq 1 30); do
    "${compose[@]}" exec -T caddy wget -qO /dev/null http://127.0.0.1:2019/config/ && break
    sleep 1
done
"${devices[@]}" --env-file "$tmp/fixture.env" -f "$tmp/compose.yml" prepare
# Use the same Make recipe as the publication targets, with only fixture files.
cat > "$tmp/fixture.mk" <<'MAKE'
include Makefile
fixture:
	$(call deploy_up,$(FIXTURE_COMPOSE))
MAKE
export FIXTURE_COMPOSE="${overlay[*]}"
activate() {
    make --no-print-directory -f "$tmp/fixture.mk" fixture
}
activate
activate
"${overlay[@]}" down
activate
# Stop the disposable CLI immediately after its real durable journal checkpoint.
cat > "$tmp/interrupt.py" <<'PYTHON'
import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / "deploy/caddy"))
import panel_devices
save = panel_devices.save
def checkpoint(path, data):
    save(path, data)
    if path.name == "pending.json":
        os._exit(73)
panel_devices.save = checkpoint
sys.exit(panel_devices.main())
PYTHON
device_args=("${devices[@]:2}" --env-file "$tmp/fixture.env" -f "$tmp/compose.yml")
openssl rand -hex 32 > "$tmp/pass"
for operation in issue revoke; do
    args=("$operation" phone)
    if [ "$operation" = issue ]; then args+=(--password-stdin); fi
    rc=0
    python3 "$tmp/interrupt.py" "${device_args[@]}" "${args[@]}" < "$tmp/pass" || rc=$?
    [ "$rc" = 73 ]
    "${overlay[@]}" down
    activate
    python3 deploy/caddy/panel_devices.py "${device_args[@]}" status
    expected=enabled
    if [ "$operation" = revoke ]; then expected=inactive; fi
    python3 deploy/caddy/panel_devices.py "${device_args[@]}" list | grep -qx "phone $expected in registry"
done
echo 'Panel Compose startup smoke passed'
