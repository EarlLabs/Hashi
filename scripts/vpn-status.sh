#!/usr/bin/env bash
# WHAT: says whether a Linux client's hashi VPN actually carries traffic: service state,
#       each route's own test through sing-box, the address the internet sees, DNS, and
#       the service's last log lines. With a LAN address as argument it also sends that
#       report to a listener there (port 54190), so nobody has to retype it.
# WHY:  "the service is running" and "a request answered" both held on the owner's
#       desktop on 2026-12-12 while nothing worked, and every diagnosis after that was
#       relayed by hand, a few words at a time. Per-route tests tell a dead route from a
#       dead DNS; sending the report over the LAN removes the relay. UUIDs and keys are
#       masked; the report goes only to the address given, never to an outside service.
# HOW:  sudo bash scripts/vpn-status.sh [LAN-ADDRESS]
set -u
S=hashi-vpn
TO="${1:-}"
REPORT=$(mktemp)
{
echo "== service: $(systemctl is-active $S 2>/dev/null)  sing-box: $(/usr/local/lib/hashi-vpn/sing-box version 2>/dev/null | head -1)"
python3 - <<'PY'
import json, urllib.request, urllib.parse, urllib.error
cfg = json.load(open("/usr/local/lib/hashi-vpn/config.json"))
api = "http://127.0.0.1:19090"
for o in cfg["outbounds"]:
    if o.get("type") != "vless":
        continue
    q = urllib.parse.quote(o["tag"], safe="")
    try:
        r = urllib.request.urlopen(f"{api}/proxies/{q}/delay?timeout=8000&url=https%3A%2F%2Fwww.gstatic.com%2Fgenerate_204", timeout=12)
        res = "OK " + str(json.load(r)["delay"]) + "ms"
    except urllib.error.HTTPError as e:
        res = "FAIL " + e.read().decode()[:80]
    except Exception as e:
        res = "FAIL " + str(e)[:80]
    print(f"route {o['server']}:{o['server_port']} sni={o['tls'].get('server_name')} -> {res}")
try:
    print("auto now:", json.load(urllib.request.urlopen(api + "/proxies/auto", timeout=3)).get("now"))
except Exception as e:
    print("clash api:", e)
PY
echo "== exit-ip: $(curl -s -m 10 https://api.ipify.org || echo none)"
echo "== dns claude.ai: $(getent hosts claude.ai | head -1)"
echo "== resolv:"; grep -v '^#' /etc/resolv.conf | head -5
echo "== routes:"; ip route 2>/dev/null | head -8; ip rule 2>/dev/null | head -8
echo "== log:"
journalctl -u $S -n 40 --no-pager -o cat 2>/dev/null \
  | sed -E 's/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/<uuid>/g' | cut -c1-220
} > "$REPORT" 2>&1
grep -E '^(route|auto now|== exit-ip)' "$REPORT"
if [ -n "$TO" ]; then
  if cat "$REPORT" > "/dev/tcp/$TO/54190" 2>/dev/null; then echo "report sent to $TO"; else echo "could not send the report to $TO"; fi
fi
rm -f "$REPORT"
