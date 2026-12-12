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
systemctl start "$S" 2>/dev/null
