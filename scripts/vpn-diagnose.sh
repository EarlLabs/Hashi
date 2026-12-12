#!/usr/bin/env bash
# WHAT: tells in one short line per route WHY a Linux client's hashi VPN fails: whether
#       the route's credentials in the local config are the current ones, whether the
#       server's name resolves (system resolver vs 1.1.1.1), and whether its port answers
#       at all from this network. Stops the VPN service for the test, starts it after.
# WHY:  on 2026-12-12 the owner's desktop ran a rebuilt sing-box whose every route failed
#       (503/504), and nothing longer than a few words could be relayed from that screen.
#       Stale credentials, a broken resolver and a provider blocking the port each need a
#       different fix; one word per check tells them apart. The expected values below are
#       truncated SHA-256 fingerprints of the owner's current routes - they confirm a match
#       without putting a credential, key or fleet address in this public repository.
#       Then each route through sing-box (several TLS fingerprints) and Xray, with no TUN.
# HOW:  sudo bash scripts/vpn-diagnose.sh
set -u
S=hashi-vpn
CFG=/usr/local/lib/hashi-vpn/config.json
[ "$(id -u)" -eq 0 ] || { echo "run it with sudo"; exit 1; }
systemctl stop "$S" 2>/dev/null; pkill -f 'sing-box run' 2>/dev/null; sleep 2
python3 - "$CFG" <<'PY'
import json, sys, socket, hashlib, struct, random
# port -> (uuid, public_key, short_id, server_name) fingerprints of the current routes
EXPECTED = {
    "443a": ("18fb8834", "64a836b1", "96c1f697", "87275481"),
    "443b": ("654bed60", "ff154ae2", "5375ad53", "6c016255"),
    "49443": ("66a135bf", "ce4f18df", "f42bf5e1", "a253c3a4"),
    "8443": ("d7269357", "f580cfd2", "dac53bdb", "9561fe30"),
}
h = lambda s: hashlib.sha256((s or "").encode()).hexdigest()[:8]

def ask(server, name):
    """One A query over UDP straight to `server`; first answer address or None."""
    q = struct.pack(">HHHHHH", random.randint(0, 65535), 0x100, 1, 0, 0, 0)
    q += b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0" + struct.pack(">HH", 1, 1)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(4)
    try:
        s.sendto(q, (server, 53)); r = s.recv(512)
    except OSError:
        return None
    i = 12
    while r[i]:
        i += r[i] + 1
    i += 5
    for _ in range(struct.unpack(">H", r[6:8])[0]):
        i += 2 if r[i] & 0xC0 == 0xC0 else r.index(0, i) + 1 - i
        t, _, _, ln = struct.unpack(">HHIH", r[i:i + 10]); i += 10
        if t == 1:
            return socket.inet_ntoa(r[i:i + 4])
        i += ln
    return None

for o in json.load(open(sys.argv[1]))["outbounds"]:
    if o.get("type") != "vless":
        continue
    tls = o.get("tls", {}); re_ = tls.get("reality", {})
    mine = (h(o.get("uuid")), h(re_.get("public_key")), h(re_.get("short_id")), h(tls.get("server_name")))
    cfg = "OK" if mine in EXPECTED.values() else ("OLD-uuid" if mine[1:] in [e[1:] for e in EXPECTED.values()] else "OLD")
    srv = o["server"]
    if srv.replace(".", "").isdigit():
        ip, dns = srv, "ip"
    else:
        try:
            sys_ip = socket.gethostbyname(srv)
        except OSError:
            sys_ip = None
        cf_ip = ask("1.1.1.1", srv)
        ip = sys_ip or cf_ip
        dns = "OK" if sys_ip and sys_ip == cf_ip else f"system={'yes' if sys_ip else 'NO'},1.1.1.1={'yes' if cf_ip else 'NO'}" + (",DIFFERENT" if sys_ip and cf_ip else "")
    tcp = "-"
    if ip:
        c = socket.socket(); c.settimeout(6)
        try:
            c.connect((ip, o["server_port"])); tcp = "OK"
        except OSError as e:
            tcp = "FAIL(" + (e.strerror or "timeout")[:20] + ")"
        finally:
            c.close()
    print(f"{o['server_port']} {o.get('tag', '')[:24]}: cfg={cfg} dns={dns} tcp={tcp}")
PY
# Step 2: the same routes through real clients, without the TUN device - one local SOCKS
# port per route and client. sing-box is tried with several TLS fingerprints and Xray
# with its default one: when tcp=OK above but a client fails here, the network filters
# that client's handshake, and the one that passes is the one to run.
XRAY_URL=https://github.com/XTLS/Xray-core/releases/download/v26.11.9/Xray-linux-64.zip
XRAY_SHA256=b651f7e1d9966ee2c1b1ee1bf8b52c72771824d3065dce96bbc8bcc19ed95f82
T=$(mktemp -d)
python3 - "$CFG" "$T" <<'PY2'
import json, sys
c = json.load(open(sys.argv[1])); T = sys.argv[2]
outs = [o for o in c["outbounds"] if o.get("type") == "vless"]
fps = ["chrome", "firefox", "safari", "randomized"]
sb_in, sb_out, sb_rules, xr_in, xr_out, xr_rules, lines = [], [], [], [], [], [], []
port = 19301
for i, o in enumerate(outs):
    row = [str(o["server_port"]), o["tag"][:20].replace(" ", "_")]
    for fp in fps:
        t = dict(o, tag=f"r{i}-{fp}", domain_resolver="boot")
        t["tls"] = dict(o["tls"], utls={"enabled": True, "fingerprint": fp})
        sb_out.append(t); sb_in.append({"type": "socks", "tag": f"i{port}", "listen": "127.0.0.1", "listen_port": port})
        sb_rules.append({"inbound": f"i{port}", "outbound": t["tag"]}); row.append(f"sb-{fp}:{port}"); port += 1
    tls = o["tls"]; re_ = tls.get("reality", {})
    xr_out.append({"tag": f"x{i}", "protocol": "vless",
        "settings": {"vnext": [{"address": o["server"], "port": o["server_port"],
                     "users": [{"id": o["uuid"], "encryption": "none", "flow": o.get("flow", "")}]}]},
        "streamSettings": {"network": "tcp", "security": "reality", "realitySettings": {
            "serverName": tls.get("server_name", ""), "fingerprint": "chrome",
            "publicKey": re_.get("public_key", ""), "shortId": re_.get("short_id", "")}}})
    xr_in.append({"tag": f"xi{i}", "listen": "127.0.0.1", "port": port, "protocol": "socks", "settings": {"udp": False}})
    xr_rules.append({"type": "field", "inboundTag": [f"xi{i}"], "outboundTag": f"x{i}"}); row.append(f"xray:{port}"); port += 1
    lines.append(" ".join(row))
json.dump({"log": {"level": "warn"}, "dns": {"servers": [{"type": "udp", "tag": "boot", "server": "1.1.1.1"}]},
           "inbounds": sb_in, "outbounds": sb_out + [{"type": "direct", "tag": "direct"}],
           "route": {"rules": sb_rules, "default_domain_resolver": "boot"}}, open(f"{T}/sb.json", "w"))
json.dump({"log": {"loglevel": "warning"}, "inbounds": xr_in, "outbounds": xr_out,
           "routing": {"rules": xr_rules}}, open(f"{T}/xr.json", "w"))
open(f"{T}/map", "w").write("\n".join(lines) + "\n")
PY2
/usr/local/lib/hashi-vpn/sing-box run -c "$T/sb.json" > "$T/sb.log" 2>&1 & SB=$!
XR=""
if [ "$(uname -m)" = x86_64 ] && curl -fsSL -m 120 -o "$T/x.zip" "$XRAY_URL" \
   && [ "$(sha256sum "$T/x.zip" | cut -d' ' -f1)" = "$XRAY_SHA256" ] \
   && python3 -c 'import zipfile,sys; zipfile.ZipFile(sys.argv[1]).extract("xray", sys.argv[2])' "$T/x.zip" "$T"; then
  chmod +x "$T/xray"; "$T/xray" run -c "$T/xr.json" > "$T/xr.log" 2>&1 & XR=$!
else echo "(xray could not be fetched - its column is skipped)"; fi
sleep 3
while read -r sport tag rest; do
  out="$sport ${tag//_/ }:"
  for item in $rest; do
    name=${item%%:*}; port=${item##*:}
    [ "$name" = xray ] && [ -z "$XR" ] && continue
    ip=$(curl -s -m 10 --socks5-hostname "127.0.0.1:$port" https://api.ipify.org)
    out="$out $name=$([ -n "$ip" ] && echo OK || echo fail)"
  done
  echo "$out"
done < "$T/map"
echo "sing-box says: $(grep -i -E 'error|fatal' "$T/sb.log" | tail -1 | sed -E 's/^.*(ERROR|FATAL)[^ ]* //' | cut -c1-100)"
kill $SB $XR 2>/dev/null; rm -rf "$T"
systemctl start "$S" 2>/dev/null
