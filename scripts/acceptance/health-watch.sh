#!/usr/bin/env bash
# Inspect the disposable health watch and interrupt its two alert paths.
set -euo pipefail
cd "$(dirname "$0")/../.."

lease=.e2e/artifacts/m43-owner
compose=(docker compose --env-file deploy/e2e.env -f deploy/docker-compose.yml)
if [[ "${M44_PRIVATE_WALK:-0}" != 1 ]]; then compose+=(-f deploy/docker-compose.dev.yml); fi
compose+=(-f deploy/docker-compose.e2e.yml
  -f deploy/docker-compose.health-stand.yml --profile prober --profile telegram-bot --profile telegram-alert-egress)

export DEV_API_PORT="${E2E_API_PORT:-54200}" DEV_DB_PORT="${E2E_DB_PORT:-54232}"
export DEV_BIND_ADDR="${E2E_BIND_ADDR:-127.0.0.1}"
export BUILDX_NO_DEFAULT_ATTESTATIONS="${BUILDX_NO_DEFAULT_ATTESTATIONS:-1}"
export DOCKER_DEFAULT_PLATFORM="${DOCKER_DEFAULT_PLATFORM:-linux/amd64}"
unset COMPOSE_PROFILES
for name in ${!HASHI_@} ${!POSTGRES_@}; do
  unset "$name"
done

container() {
  local id
  id=$(docker ps -aq --filter "label=com.docker.compose.project=$project" \
    --filter "label=com.docker.compose.service=$1")
  if [[ -z "$id" || "$id" == *$'\n'* ]]; then
    echo "Expected one disposable $1 container." >&2
    return 1
  fi
  echo "$id"
}

copy_private() {
  docker exec "$control" cat "/tmp/m43-watch/$1" |
    docker exec -i "$target" sh -ec 'umask 077; set -C; cat > "$1"' sh "/tmp/$2"
}

wait_fixture() {
  local name=$1
  for _ in {1..300}; do
    for id in "${started[@]}"; do
      if [[ $(docker inspect -f '{{.State.Running}}' "$id") != true ]]; then
        echo "A fixture service stopped while waiting for $name." >&2
        return 1
      fi
    done
    docker exec "$control" test -f "/tmp/m43-watch/$name" && return 0
    if docker exec "$control" test -f /tmp/m43-watch/failed; then
      echo "Fixture setup failed." >&2
      docker exec "$control" cat /tmp/m43-watch/failed >&2
      return 1
    fi
    sleep 0.2
  done
  echo "Timed out waiting for fixture $name." >&2
  return 1
}

if [[ $# != 1 ]]; then
  echo "Expected one health-watch action." >&2
  exit 2
fi

if [[ "$1" == reserve || ( "$1" == up && -z "${M43_GATE_PROJECT:-}" ) ]]; then
  project=hashi-m43-$(.venv/bin/python -c 'import uuid; print(uuid.uuid4().hex)')
  mkdir -p .e2e/artifacts
  mkdir "$lease" || { echo "A health walk already owns this checkout." >&2; exit 1; }
  echo "$project" >"$lease/project"
  # A named container reserves this engine across concurrent checkouts.
  create=(docker create)
  if [[ "${M44_PRIVATE_WALK:-0}" == 1 ]]; then create+=(--pull never); fi
  if ! "${create[@]}" --cidfile "$lease/guard" --name hashi-m43-stand-lock --label "io.hashi.owner=$project" \
      --entrypoint /bin/true postgres:16.4-alpine >/dev/null; then
    rm -f "$lease/project" "$lease/guard"
    rmdir "$lease"
    exit 1
  fi
  guard=$(cat "$lease/guard")
else
  read -r project <"$lease/project"
  [[ "$project" =~ ^hashi-m43-[0-9a-f]{32}$ ]] || exit 1
  [[ "${M43_GATE_PROJECT:-$project}" == "$project" ]] || exit 1
  guard=$(cat "$lease/guard")
  owner=$(docker inspect -f '{{index .Config.Labels "io.hashi.owner"}}' "$guard")
  [[ "$owner" == "$project" ]] || { echo "Stand ownership mismatch." >&2; exit 1; }
fi

release() {
  docker rm -v "$guard" >/dev/null || return 1
  rm -f "$lease/project" "$lease/guard" "$lease/booting"
  rmdir "$lease"
}

empty_regular_project() {
  local resource existing
  for resource in container volume network; do
    local -a flags=(-q)
    if [[ "$resource" == container ]]; then flags+=(-a); fi
    existing=$(docker "$resource" ls "${flags[@]}" \
      --filter label=com.docker.compose.project=hashi-e2e) || return 1
    [[ -z "$existing" ]] || { echo "The regular e2e project must be down." >&2; return 1; }
  done
}

if [[ "${M44_PRIVATE_WALK:-0}" == 1 ]]; then
  compose+=(-f deploy/docker-compose.private-control.yml)
fi
compose+=(-p "$project")
if [[ "${ACCEPTANCE_BROWSER:-0}" == 1 ]]; then compose+=(--profile browser); fi
export M43_FIXTURE_DIR="$PWD/.e2e/artifacts/$project"

cleanup() {
  M43_GATE_PROJECT="$project" make e2e-down "COMPOSE_E2E=${compose[*]} --profile browser --profile health-nodes" || return 1
  rm -f "$M43_FIXTURE_DIR/"{leaf,awg0}.conf
  if [[ -d "$M43_FIXTURE_DIR" ]]; then rmdir "$M43_FIXTURE_DIR"; fi
  release
}

case "$1" in
  reserve)
    if ! empty_regular_project; then release; exit 1; fi
    echo "$project"
    ;;
  release) [[ "${M43_GATE_PROJECT:-}" == "$project" ]] && release ;;
  up)
    if ! empty_regular_project; then release; exit 1; fi
    trap 's=$?; if (( s )); then cleanup || exit 1; fi' EXIT
    trap 'exit 1' INT TERM
    touch "$lease/booting"
    if [[ "${M44_PRIVATE_WALK:-0}" == 1 ]]; then
      services=(db control)
      if [[ "${ACCEPTANCE_BROWSER:-0}" == 1 ]]; then services+=(browser); fi
      if ! "${compose[@]}" config --format json "${services[@]}" 2>/dev/null |
        .venv/bin/python .e2e/private_mounts.py "${services[@]}" 2>/dev/null; then
        echo "Private stand mount or service isolation refused." >&2
        exit 1
      fi
      "${compose[@]}" up -d --no-build --pull never --wait "${services[@]}"
    else
      (umask 077; .venv/bin/python .e2e/gen_egress_configs.py)
      "${compose[@]}" up -d --build --wait
    fi
    ;;
  project) echo "$project" ;;
  psql) "${compose[@]}" exec -T db sh -c 'exec psql -v ON_ERROR_STOP=1 -q -U "$POSTGRES_USER" -d "$POSTGRES_DB"' ;;
  down) [[ -f "$lease/booting" ]] && cleanup ;;
  setup)
    control=$(container control)
    started=("$control")
    if docker exec "$control" test -e /tmp/m43-watch; then
      echo "This fixture already exists. Use a fresh stand for setup." >&2
      exit 1
    fi
    "${compose[@]}" --profile health-nodes up -d --wait --no-build m43-hop-entry m43-hop-leaf
    "${compose[@]}" --profile health-nodes up -d --no-build --no-deps m43-entry m43-leaf
    docker cp .e2e/health_nodes.py "$control:/tmp/m43-nodes.py"
    docker exec -d "$control" python /tmp/m43-nodes.py
    for role in entry leaf; do
      wait_fixture "$role.json"
      target=$(container "m43-$role")
      copy_private "$role.json" node.json
      docker exec "$target" touch /tmp/start
      started+=("$target")
      docker exec "$control" rm "/tmp/m43-watch/$role.json"
      docker exec "$control" touch "/tmp/m43-watch/$role.started"
    done
    wait_fixture hop.json
    for role in leaf entry; do
      target=$(container "m43-hop-$role")
      docker cp .e2e/health_hop.py "$target:/tmp/health_hop.py"
      copy_private "$role.conf" m43hop.conf
      copy_private hop.json hop.json
      docker exec "$target" touch /tmp/start
      started+=("$target")
      docker exec "$control" rm "/tmp/m43-watch/$role.conf"
    done
    wait_fixture ready
    ;;
  hop-cut)
    docker exec "$(container m43-hop-entry)" sh -ec '
      peer=$(awg show m43hop peers)
      [ -z "$peer" ] || awg set m43hop peer "$peer" remove' >/dev/null 2>&1
    ;;
  hop-heal)
    docker exec "$(container m43-hop-entry)" sh -ec '
      umask 077
      trap "rm -f /tmp/m43-restore.conf" EXIT
      awg-quick strip /tmp/m43hop.conf >/tmp/m43-restore.conf
      awg setconf m43hop /tmp/m43-restore.conf' >/dev/null 2>&1
    ;;
  transport-stop|transport-start)
    docker "${1#transport-}" "$(container m43-leaf)" >/dev/null
    ;;
  inside-stop|drop-one|ssh-stop)
    docker exec "$(container control)" touch "/tmp/m43-watch/$1"
    ;;
  inside-start|ssh-start)
    docker exec "$(container control)" rm -f "/tmp/m43-watch/${1%-start}-stop"
    ;;
  delivery-stop|delivery-start)
    primary=$(container telegram-alert-primary)
    secondary=$(container telegram-alert-egress)
    docker "${1#delivery-}" "$primary" "$secondary" >/dev/null
    ;;
  state)
    docker exec -i "$(container db)" sh -c 'exec psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
SELECT n.name, h.status, h.checked_at, h.failing_streak, h.passing_streak
FROM node_health h JOIN nodes n ON n.id=h.node_id WHERE n.name IN ('m43-entry','m43-leaf') ORDER BY n.name;
SELECT n.name, r."check", r.level, r.outcome, r.reason
FROM node_health_results r JOIN nodes n ON n.id=r.node_id WHERE n.name IN ('m43-entry','m43-leaf') ORDER BY n.name, r."check";
SELECT n.name, a.kind, a.failed_check, a.failed_level, a.attempts, a.delivered_at
FROM health_alerts a JOIN nodes n ON n.id=a.node_id WHERE n.name IN ('m43-entry','m43-leaf') ORDER BY a.created_at;
SQL
    ;;
  messages)
    docker exec -i "$(container telegram)" python - <<'PY'
import json
import os
import re
import urllib.request

port = int(os.environ["FAKE_TELEGRAM_PORT"])
with urllib.request.urlopen(f"http://localhost:{port}/_test/sent", timeout=5) as response:
    for message in json.load(response)["result"]:
        text = message.get("text", "")
        if re.fullmatch(r"m43-(entry|leaf) (recovered|down: (port|handshake|tunnel|hop|ssh) \((address|inside)\))", text):
            print(text)
        else:
            raise SystemExit("Unexpected message on the dedicated stand")
PY
    ;;
  *) echo "Usage: $0 {up|down|setup|inside-stop|inside-start|hop-cut|hop-heal|drop-one|transport-stop|transport-start|ssh-stop|ssh-start|delivery-stop|delivery-start|state|messages}" >&2; exit 2 ;;
esac
