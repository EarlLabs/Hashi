#!/usr/bin/env bash
# Replay each TCP profile and binding on a fresh M44 lease.

set -euo pipefail
cd "$(dirname "$0")/../.."
for M47_TRANSPORT in vless-reality vless-xhttp; do
  for M47_ROUTE in shared dedicated; do (
    export M47_TRANSPORT M47_ROUTE M47_EMPTY_STAND=1 M44_PRIVATE_WALK=1
    unset M43_GATE_PROJECT ACCEPTANCE_BROWSER
    stand=scripts/acceptance/health-watch.sh
    "$stand" up
    cleanup() {
      local status=$?
      scripts/acceptance/private-nodes.sh down || status=1
      "$stand" down || status=1
      exit "$status"
    }
    trap cleanup EXIT
    .venv/bin/python -m pytest -q tests/e2e/control/test_tcp_hop_stand.py
  ); done
done
