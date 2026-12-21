#!/usr/bin/env bash
# Operate only on namespaces belonging to the currently leased empty acceptance stand.
set -euo pipefail
cd "$(dirname "$0")/../.."
die() { echo "Private stand operation refused." >&2; exit 1; }
project=$(scripts/acceptance/health-watch.sh project)
[[ "$project" =~ ^hashi-m43-[0-9a-f]{32}$ ]] || die
flags=-q
if [[ ${1:-} == down ]]; then flags=-aq; fi
control=$(docker ps "$flags" --filter "label=com.docker.compose.project=$project" \
  --filter "label=com.docker.compose.service=control" \
  --filter label=io.hashi.acceptance.private-nodes=true)
[[ "$control" =~ ^[0-9a-f]{12}$ ]] || die
export M44_PROJECT="$project"
compose=(docker compose --env-file /dev/null -p "$project-private" -f deploy/docker-compose.private-stand.yml)
cpctl() { docker exec "$control" python /tmp/private_node_control.py "$@"; }
box() { "${compose[@]}" exec -T "$@"; }
measure() {
  local mode=$1 actor=$2 route=$3 expected=$4
  if [[ $mode == remember || $mode == missing ]]; then
    docker exec -i "$control" python /tmp/private_node_control.py measure <<<"$mode $actor $route"
  else
    docker exec -i "$control" python /tmp/private_node_control.py measure <<<"$mode $actor $route" |
      box device python3 /tmp/check.py "$expected"
  fi
}
ordinary() {
  for actor in assigned ordinary; do
    for route in ordinary xhttp; do measure link "$actor" "$route" shared; done
  done
}
case "${1:-}" in
  healthy)
    [[ $# == 1 && $(docker inspect -f '{{.State.Health.Status}}' "$control") == healthy ]] || die
    ;;
  project) [[ $# == 1 ]] || die; echo "$project" ;;
  query)
    [[ $# == 1 ]] || die
    docker cp scripts/acceptance/query.py "$control:/tmp/m44-query.py"
    docker exec -i -e E2E_DB_HOST=db -e E2E_DB_PORT=5432 "$control" python /tmp/m44-query.py --stand-stdin
    ;;
  nodes)
    [[ $# == 1 ]] || die
    existing=$("${compose[@]}" ps -aq)
    [[ -z "$existing" ]] || die
    docker image inspect hashi-e2e-m43-prober >/dev/null || die
    if [[ ${M47_EMPTY_STAND:-0} == 1 ]]; then
      docker image inspect hashi-e2e-m44-device >/dev/null || die
    else
      docker build -t hashi-e2e-m44-device - < .e2e/private-device.Dockerfile
    fi
    "${compose[@]}" up -d --pull never
    docker cp .e2e/private_node_control.py "$control:/tmp/private_node_control.py"
    docker cp .e2e/private_ssh.py "$control:/tmp/private_ssh.py"
    uid=$(docker exec "$control" id -u)
    [[ "$uid" =~ ^[0-9]+$ ]] || die
    docker exec -u 0 "$control" chown "$uid" /run/m44-jobs/{entry,shared,private}
    docker exec -d "$control" python /tmp/private_ssh.py
    docker cp .e2e/health_nodes.py "$control:/tmp/health_nodes.py"
    for role in entry shared private; do
      box "$role" sh -ec 'cat >/run/private-stand/runtime.py' < .e2e/private_node_runtime.py
      "${compose[@]}" exec -d "$role" python3 /run/private-stand/runtime.py "$role"
    done
    bash scripts/client-setup-macos.sh --subscription-stdin --print-runner <<< 'https://stand.invalid/sub/unused' |
      box device sh -ec 'umask 077; cat >/tmp/hashi-vpn.sh'
    box device sh -ec 'cat >/tmp/check-client.py' < .e2e/private_mac_client.py
    box device sh -ec 'cat >/tmp/check.py' < .e2e/private_client.py
    box observer sh -ec 'cat >/run/private-stand/observer.py' < .e2e/private_exit_observer.py
    "${compose[@]}" exec -d observer python3 -B /run/private-stand/observer.py 192.88.99.20 18044
    box observer python3 -c '
import socket, sys, time
for _ in range(50):
    try:
        with socket.create_connection(("192.88.99.20", 18044), timeout=1):
            sys.exit(0)
    except OSError:
        time.sleep(0.1)
sys.exit(1)' >/dev/null 2>&1 || { echo M44_OBSERVER_START >&2; exit 1; }
    cpctl nodes
    ;;
  user) [[ $# == 2 && $2 =~ ^(assigned|ordinary|later)$ ]] || die; cpctl user "$2" ;;
  assign) [[ $# == 2 && $2 =~ ^(assigned|everyone)$ ]] || die; cpctl assign "$2" ;;
  inspect) [[ $# == 1 ]] || die; cpctl inspect ;;
  later-link) [[ $# == 1 ]] || die; cpctl later-link ;;
  shared|dedicated) [[ $# == 1 ]] || die; cpctl "$1" ;;
  client-list|client-connect|client-check|client-outage)
    [[ $# == 1 ]] || die
    cpctl client-document | box device env HASHI_SUBSCRIPTION_STDIN=1 HASHI_XRAY=/usr/local/bin/xray \
      python3 /tmp/check-client.py "$1"
    ;;
  tcp)
    [[ $# == 3 && $2 =~ ^(shared|dedicated)$ && $3 =~ ^vless-(reality|xhttp)$ ]] || die
    cpctl "$2" "$3"
    ;;
  tcp-health) [[ $# == 2 && $2 =~ ^(pass|fail)$ ]] || die; cpctl tcp-health "$2" ;;
  identities) [[ $# == 1 ]] || die; cpctl identities ;;
  routing)
    [[ $# == 1 ]] || die
    box private sh -ec 'cat >/run/private-stand/observer.py' < .e2e/private_exit_observer.py
    "${compose[@]}" exec -d private python3 -B /run/private-stand/observer.py 192.88.99.13 18044
    for role in entry shared private; do
      box "$role" sh -ec 'cat >/run/private-stand/observer.py' < .e2e/private_exit_observer.py
      "${compose[@]}" exec -d "$role" python3 -B /run/private-stand/observer.py 127.0.0.1 18044
      box "$role" python3 -c '
import http.client, time
for _ in range(30):
    connection = http.client.HTTPConnection("127.0.0.1", 18044, timeout=1)
    try:
        connection.request("GET", "/")
        if connection.getresponse().read() == b"127.0.0.1":
            break
    except OSError:
        pass
    finally:
        connection.close()
    time.sleep(0.1)
else:
    raise SystemExit("Refused-range observer unavailable.")'
    done
    cpctl routing
    ;;
  cut-tcp)
    [[ $# == 2 && $2 =~ ^(shared|private)$ ]] || die
    box "$2" python3 - < .e2e/private_cut_tcp.py
    ;;
  tcp-check)
    [[ $# == 4 && $2 =~ ^(assigned|ordinary)$ && $3 =~ ^(ordinary|xhttp|dedicated)$ && $4 =~ ^(entry|closed|refused|shared|private)$ ]] || die
    if [[ $4 == closed ]]; then box observer touch /run/private-stand/watch; fi
    measure link "$2" "$3" "$4"
    if [[ $4 == closed ]]; then
      box observer test ! -e /run/private-stand/received
      box observer rm /run/private-stand/watch
    fi
    ;;
  check-shared) [[ $# == 1 ]] || die; ordinary ;;
  apply)
    [[ $# == 1 ]] || die
    cpctl apply
    ;;
  cut)
    [[ $# == 1 ]] || die
    box entry sh -ec 'test -f /run/m44-jobs/entry/dedicated-interface; read -r name </run/m44-jobs/entry/dedicated-interface; awg-quick down "/run/private-stand/$name.conf"' >/dev/null 2>&1
    ;;
  check-private|check-restricted)
    [[ $# == 1 ]] || die
    ordinary
    for route in direct dedicated; do
      measure link assigned "$route" private
      measure missing ordinary "$route" closed
      measure denied ordinary "$route" closed
      if [[ $1 == check-restricted ]]; then
        for actor in ordinary later later-link; do measure stale "$actor" "$route" closed; done
      fi
    done
    ;;
  check-later)
    [[ $# == 1 ]] || die
    for actor in later later-link; do
      measure link "$actor" ordinary shared
      for route in direct dedicated; do measure missing "$actor" "$route" closed; done
    done
    ;;
  check-public)
    [[ $# == 1 ]] || die
    ordinary
    for route in direct dedicated; do
      measure link assigned "$route" private
      for actor in ordinary later later-link; do
        measure remember "$actor" "$route" private
        measure stale "$actor" "$route" private
      done
    done
    ;;
  check-privacy)
    [[ $# == 1 ]] || die
    for role in entry shared private device observer decoy; do
      id=$("${compose[@]}" ps -q "$role")
      [[ -n "$id" && $(docker inspect -f '{{.HostConfig.LogConfig.Type}}' "$id") == none ]] || die
    done
    docker logs "$control" 2>&1 | docker exec -i "$control" python /tmp/private_node_control.py privacy
    ;;
  check-public-refresh) [[ $# == 1 ]] || die; cpctl public-refresh ;;
  check-refresh) [[ $# == 1 ]] || die; cpctl restricted-refresh ;;
  check-outage)
    [[ $# == 1 ]] || die
    cpctl audit-before
    measure link assigned dedicated closed
    measure link assigned direct private
    ordinary
    cpctl audit-after
    ;;
  down) [[ $# == 1 ]] || die; "${compose[@]}" down -v ;;
  *) die ;;
esac
