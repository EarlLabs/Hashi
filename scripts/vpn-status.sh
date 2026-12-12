#!/usr/bin/env bash
# WHAT: a few lines that say whether a Linux client's hashi VPN actually carries traffic:
#       service state, the route sing-box chose, the address the internet sees, whether
#       names resolve, and whether a site that needs the VPN opens.
# WHY:  "the service is running" and "a request answered" both held on the owner's
#       desktop on 2026-12-12 while nothing worked for them - a reachable-anyway test page
#       proves nothing about the tunnel. The address the internet sees, compared with the
#       subscription's routes, does.
# HOW:  sudo bash scripts/vpn-status.sh [SERVICE]      prints a short STATUS block
set -u
S="${1:-hashi-vpn}"
STATE=$(systemctl is-active "$S" 2>/dev/null)
ROUTE=$(curl -s -m 3 http://127.0.0.1:19090/proxies/auto | sed -n 's/.*"now":"\([^"]*\)".*/\1/p')
EXIT_IP=$(curl -s -m 10 https://api.ipify.org || echo none)
SERVERS=$(python3 -c '
import json
c=json.load(open("/usr/local/lib/hashi-vpn/config.json"))
print(" ".join(sorted({o["server"] for o in c["outbounds"] if o.get("type")=="vless"})))' 2>/dev/null)
DNS=$(getent hosts claude.ai | awk '{print $1}' | head -1)
CLAUDE=$(curl -s -o /dev/null -m 10 -w '%{http_code}' https://claude.ai/ || echo fail)
TUN=$(ip -o link show 2>/dev/null | grep -c -E 'tun|sing')
echo "================ STATUS ================"
echo "service=$STATE  route=${ROUTE:-none}  tun-devices=$TUN"
echo "exit-ip=$EXIT_IP  servers=[$SERVERS]"
echo "claude.ai: dns=${DNS:-fail} http=$CLAUDE"
journalctl -u "$S" -n 5 --no-pager -o cat 2>/dev/null | sed -E 's/[0-9a-f]{8}-[0-9a-f-]{27}/<uuid>/g' | cut -c1-160
