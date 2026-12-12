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
#       Then the same routes through sing-box with no TUN, and the clock against the web.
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
# Step 2: the same routes through sing-box itself, without the TUN device - one local
# SOCKS port per route. Passing here while the service fails points at the TUN side;
# failing here with tcp=OK above points at the handshake (clock, keys, filtering).
echo "clock: $(date -u +%H:%M:%S) UTC here, $(curl -sI -m 8 https://ya.ru 2>/dev/null | sed -n 's/^[Dd]ate: .* \([0-9:]*\) GMT.*/\1/p') UTC on the web"
T=$(mktemp -d)
python3 - "$CFG" "$T/c.json" <<'PY2'
import json, sys
c = json.load(open(sys.argv[1]))
outs = [o for o in c["outbounds"] if o.get("type") == "vless"]
for i, o in enumerate(outs):
    o["domain_resolver"] = "boot"
    o["tag"] = f'{o["tag"]}#{i}'  # sing-box refuses two routes with one name
json.dump({
    "log": {"level": "warn"},
    "dns": {"servers": [{"type": "udp", "tag": "boot", "server": "1.1.1.1"}]},
    "inbounds": [{"type": "socks", "tag": f"in{i}", "listen": "127.0.0.1", "listen_port": 19301 + i} for i in range(len(outs))],
    "outbounds": outs + [{"type": "direct", "tag": "direct"}],
    "route": {"rules": [{"inbound": f"in{i}", "outbound": o["tag"]} for i, o in enumerate(outs)],
              "default_domain_resolver": "boot"},
}, open(sys.argv[2], "w"))
for i, o in enumerate(outs):
    print(19301 + i, o["server_port"], o["tag"][:24].replace(" ", "_"), file=open(sys.argv[2] + ".map", "a"))
PY2
/usr/local/lib/hashi-vpn/sing-box run -c "$T/c.json" > "$T/log" 2>&1 & SB=$!
sleep 3
while read -r port sport tag; do
  ip=$(curl -s -m 12 --socks5-hostname "127.0.0.1:$port" https://api.ipify.org)
  if [ -n "$ip" ]; then echo "$sport ${tag//_/ }: singbox=OK"
  else echo "$sport ${tag//_/ }: singbox=FAIL $(grep -i -E 'error|fatal' "$T/log" | tail -1 | sed -E 's/^.*(ERROR|FATAL)//' | cut -c1-90)"; fi
done < "$T/c.json.map"
kill $SB 2>/dev/null; rm -rf "$T"
systemctl start "$S" 2>/dev/null
