#!/usr/bin/env bash
# WHAT: finds a client that gets through from THIS network and installs it as the VPN
#       service, in one run. Tests every route already in the local config through
#       sing-box (four TLS fingerprints) and through Xray, then installs the first kind
#       that passes: sing-box alone with the passing fingerprint, or - if only Xray
#       passes - Xray behind a sing-box TUN. Ends with one line: works or not.
# WHY:  on 2026-12-12 the owner's desktop reached every server port (tcp OK, keys current)
#       yet sing-box failed on every route from that home network, while Xray had passed
#       from the same network earlier. Relaying each test result by hand cost hours; this
#       script makes the choice itself. Routes come from the machine's own config, so no
#       credential travels; the Xray build is pinned by checksum like sing-box.
# HOW:  sudo bash scripts/client-autofix-linux.sh
#       Run client-rebuild-linux.sh first if the service still has its pre-2026 config.
#       Old files are kept as .bak-<time>.

set -u
S=hashi-vpn
DIR=/usr/local/lib/hashi-vpn
SB="$DIR/sing-box"
XRAY_URL=https://github.com/XTLS/Xray-core/releases/download/v26.11.9/Xray-linux-64.zip
XRAY_SHA256=b651f7e1d9966ee2c1b1ee1bf8b52c72771824d3065dce96bbc8bcc19ed95f82
die() { echo; echo "RESULT: NOT FIXED - $1"; exit 1; }
[ "$(id -u)" -eq 0 ] || die "run it with sudo"
[ -x "$SB" ] && [ -r "$DIR/config.json" ] || die "no rebuilt config - run client-rebuild-linux.sh first"
STAMP=$(date +%Y%m%d%H%M%S)
T=$(mktemp -d); trap 'kill $(jobs -p) 2>/dev/null; rm -rf "$T"' EXIT

echo "stopping the VPN for the test..."
systemctl stop "$S" 2>/dev/null; pkill -f 'sing-box run' 2>/dev/null; pkill -x xray 2>/dev/null; sleep 2

echo "fetching Xray 26.11.9..."
XR_OK=0
if [ "$(uname -m)" = x86_64 ] && curl -fsSL -m 120 -o "$T/x.zip" "$XRAY_URL" \
   && [ "$(sha256sum "$T/x.zip" | cut -d' ' -f1)" = "$XRAY_SHA256" ] \
   && python3 -c 'import zipfile,sys; zipfile.ZipFile(sys.argv[1]).extract("xray", sys.argv[2])' "$T/x.zip" "$T"; then
  chmod +x "$T/xray"; XR_OK=1
else echo "(Xray unavailable - testing sing-box only)"; fi

# Test matrix: one local SOCKS port per (route, client). Server names are resolved here,
# with the VPN down, and the addresses kept for the final config.
python3 - "$DIR/config.json" "$T" <<'PY'
import json, socket, sys
c = json.load(open(sys.argv[1])); T = sys.argv[2]
outs = [o for o in c["outbounds"] if o.get("type") == "vless"]
fps = ["chrome", "firefox", "safari", "randomized"]
sb_in, sb_out, sb_rules, xr_in, xr_out, xr_rules, tests = [], [], [], [], [], [], []
port = 19301
for i, o in enumerate(outs):
    try:
        o["ip"] = socket.gethostbyname(o["server"])
    except OSError:
        continue
    for fp in fps:
        t = {k: v for k, v in o.items() if k != "ip"}
        t.update(tag=f"r{i}-{fp}", server=o["ip"])
        t.pop("domain_resolver", None)
        t["tls"] = dict(o["tls"], utls={"enabled": True, "fingerprint": fp})
        sb_out.append(t)
        sb_in.append({"type": "socks", "tag": f"i{port}", "listen": "127.0.0.1", "listen_port": port})
        sb_rules.append({"inbound": f"i{port}", "outbound": t["tag"]})
        tests.append({"port": port, "route": i, "client": "sb-" + fp}); port += 1
    tls = o["tls"]; r = tls.get("reality", {})
    xr_out.append({"tag": f"x{i}", "protocol": "vless",
        "settings": {"vnext": [{"address": o["ip"], "port": o["server_port"],
                     "users": [{"id": o["uuid"], "encryption": "none", "flow": o.get("flow", "")}]}]},
        "streamSettings": {"network": "tcp", "security": "reality", "realitySettings": {
            "serverName": tls.get("server_name", ""), "fingerprint": "chrome",
            "publicKey": r.get("public_key", ""), "shortId": r.get("short_id", "")}}})
    xr_in.append({"tag": f"xi{i}", "listen": "127.0.0.1", "port": port, "protocol": "socks", "settings": {"udp": False}})
    xr_rules.append({"type": "field", "inboundTag": [f"xi{i}"], "outboundTag": f"x{i}"})
    tests.append({"port": port, "route": i, "client": "xray"}); port += 1
json.dump({"log": {"level": "warn"}, "inbounds": sb_in, "outbounds": sb_out + [{"type": "direct", "tag": "direct"}],
           "route": {"rules": sb_rules}}, open(f"{T}/sb.json", "w"))
json.dump({"log": {"loglevel": "warning"}, "inbounds": xr_in, "outbounds": xr_out,
           "routing": {"rules": xr_rules}}, open(f"{T}/xr.json", "w"))
json.dump({"outs": outs, "tests": tests, "xr_out": xr_out}, open(f"{T}/plan.json", "w"))
PY
[ -s "$T/plan.json" ] || die "could not read the routes from $DIR/config.json"

"$SB" run -c "$T/sb.json" > "$T/sb.log" 2>&1 &
[ "$XR_OK" = 1 ] && { "$T/xray" run -c "$T/xr.json" > "$T/xr.log" 2>&1 & }
sleep 3
echo "testing every route with every client (about a minute)..."
python3 - "$T" <<'PY' > "$T/passed"
import json, subprocess, sys
T = sys.argv[1]; plan = json.load(open(f"{T}/plan.json"))
for t in plan["tests"]:
    r = subprocess.run(["curl", "-s", "-m", "10", "--socks5-hostname", f"127.0.0.1:{t['port']}",
                        "https://api.ipify.org"], capture_output=True, text=True)
    ok = bool(r.stdout.strip())
    o = plan["outs"][t["route"]]
    print(f"{o['server_port']} {o['tag'][:24]} {t['client']} {'OK' if ok else 'fail'}", file=sys.stderr)
    if ok:
        print(t["route"], t["client"])
PY
kill $(jobs -p) 2>/dev/null; sleep 1

# Choose: sing-box alone if any fingerprint passes (one process, fewer parts), else Xray.
CHOICE=$(python3 - "$T" <<'PY'
import collections, sys
rows = [l.split() for l in open(sys.argv[1] + "/passed") if l.strip()]
by = collections.defaultdict(set)
for route, client in rows:
    by[client].add(int(route))
sb = sorted(((len(v), k) for k, v in by.items() if k.startswith("sb-")), reverse=True)
if sb:
    print(sb[0][1], *sorted(by[sb[0][1]]))
elif by.get("xray"):
    print("xray", *sorted(by["xray"]))
PY
)
[ -n "$CHOICE" ] || { systemctl start "$S" 2>/dev/null; die "no client passed on any route from this network"; }
echo "chosen: $CHOICE"

python3 - "$T" "$DIR" $CHOICE <<'PY' || die "could not write the final config"
import json, sys
T, DIR, client, routes = sys.argv[1], sys.argv[2], sys.argv[3], [int(x) for x in sys.argv[4:]]
plan = json.load(open(f"{T}/plan.json"))
outs = [plan["outs"][i] for i in routes]
ips = sorted({o["ip"] for o in plan["outs"]})
dns = {"servers": [{"type": "https", "tag": "remote", "server": "1.1.1.1", "detour": "proxy"}],
       "final": "remote", "strategy": "ipv4_only"}
rules = [{"action": "sniff"}, {"protocol": "dns", "action": "hijack-dns"},
         {"ip_is_private": True, "outbound": "direct"},
         {"ip_cidr": [f"{i}/32" for i in ips], "outbound": "direct"}]
tun = [{"type": "tun", "tag": "tun-in", "address": ["172.19.0.1/30"], "mtu": 1400,
        "auto_route": True, "strict_route": True, "stack": "system"}]
api = {"clash_api": {"external_controller": "127.0.0.1:19090"}}
if client.startswith("sb-"):
    fp = client[3:]
    vl = []
    for n, o in enumerate(outs):
        t = {k: v for k, v in o.items() if k not in ("ip", "domain_resolver")}
        t.update(tag=f"route{n}-{o['server_port']}", server=o["ip"])
        t["tls"] = dict(o["tls"], utls={"enabled": True, "fingerprint": fp})
        vl.append(t)
    obs = [{"type": "urltest", "tag": "proxy", "outbounds": [v["tag"] for v in vl],
            "url": "https://www.gstatic.com/generate_204", "interval": "30s", "tolerance": 100}] + vl
    run = f'#!/bin/sh\nexec {DIR}/sing-box run -c {DIR}/config.json\n'
else:
    xo = [plan["xr_out"][i] for i in routes]
    for n, x in enumerate(xo):
        x["tag"] = f"x{n}"
    json.dump({"log": {"loglevel": "warning"},
               "inbounds": [{"listen": "127.0.0.1", "port": 10808, "protocol": "socks", "settings": {"udp": True}}],
               "outbounds": xo,
               "observatory": {"subjectSelector": ["x"], "probeUrl": "https://www.gstatic.com/generate_204", "probeInterval": "30s"},
               "routing": {"balancers": [{"tag": "b", "selector": ["x"], "strategy": {"type": "leastPing"}}],
                           "rules": [{"type": "field", "network": "tcp,udp", "balancerTag": "b"}]}},
              open(f"{T}/xray.json", "w"), indent=1)
    rules.insert(3, {"process_name": ["xray"], "outbound": "direct"})
    obs = [{"type": "socks", "tag": "proxy", "server": "127.0.0.1", "server_port": 10808}]
    run = (f'#!/bin/sh\n{DIR}/xray run -c {DIR}/xray.json &\nXR=$!\ntrap "kill $XR" EXIT INT TERM\nsleep 1\n'
           f'{DIR}/sing-box run -c {DIR}/config.json\n')
json.dump({"log": {"level": "warn"}, "dns": dns, "inbounds": tun,
           "outbounds": obs + [{"type": "direct", "tag": "direct"}],
           "route": {"rules": rules, "final": "proxy", "auto_detect_interface": True},
           "experimental": api}, open(f"{T}/final.json", "w"), indent=1)
open(f"{T}/run.sh", "w").write(run)
PY
"$SB" check -c "$T/final.json" || die "sing-box rejected the final config - nothing was changed"
[ -f "$T/xray.json" ] && { "$T/xray" run -test -c "$T/xray.json" >/dev/null || die "Xray rejected its config - nothing was changed"; }

cp -p "$DIR/config.json" "$DIR/config.json.bak-$STAMP"
install -m 600 "$T/final.json" "$DIR/config.json"
install -m 755 "$T/run.sh" "$DIR/run.sh"
[ -f "$T/xray.json" ] && { install -m 755 "$T/xray" "$DIR/xray"; install -m 600 "$T/xray.json" "$DIR/xray.json"; }
UNIT=/etc/systemd/system/$S.service
[ -f "$UNIT" ] && cp -p "$UNIT" "$UNIT.bak-$STAMP"
for d in $(systemctl show -p DropInPaths --value "$S"); do
  grep -q '^ExecStart' "$d" 2>/dev/null && mv "$d" "$d.bak-$STAMP"
done
cat > "$UNIT" <<UNITEOF
[Unit]
Description=hashi VPN
After=network-online.target
Wants=network-online.target

[Service]
ExecStart=$DIR/run.sh
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
UNITEOF
systemctl daemon-reload
systemctl start "$S"
echo "starting, waiting 20 s..."
sleep 20
EXIT_IP=$(curl -s -m 15 https://api.ipify.org)
echo
if [ -n "$EXIT_IP" ] && grep -q "\"$EXIT_IP/32\"" "$DIR/config.json" 2>/dev/null || \
   { [ -n "$EXIT_IP" ] && python3 -c 'import json,sys; c=json.load(open(sys.argv[1])); sys.exit(0 if any(sys.argv[2] in str(r) for r in c["route"]["rules"]) else 1)' "$DIR/config.json" "$EXIT_IP"; }; then
  echo "RESULT: WORKS ($CHOICE), internet sees $EXIT_IP"
elif [ -n "$EXIT_IP" ]; then
  echo "RESULT: traffic flows but leaves as $EXIT_IP - not through a node"
else
  echo "RESULT: NOT FIXED - service started but nothing gets out"
fi
