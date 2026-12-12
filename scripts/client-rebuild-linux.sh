#!/usr/bin/env bash
# WHAT: rebuilds a Linux client's sing-box VPN service from the routes ALREADY in its old
#       config: takes every VLESS outbound found there, writes a config in the current
#       sing-box format with all of them in one `urltest` group, installs the pinned
#       sing-box, and points the systemd service (`hashi-vpn`) at both. No subscription
#       URL, no apt, no network beyond the sing-box download.
# WHY:  on 2026-12-12 the owner's desktop stopped connecting after the nodes moved to Xray
#       26.11.9: its sing-box was too old, and its hand-written config was in a format the
#       new sing-box rejects, so swapping the binary alone (client-update-sing-box-linux.sh)
#       changed nothing. That machine could not take a pasted subscription URL and its apt
#       was broken, which ruled out client-setup-linux.sh and an SSH session. The person's
#       credentials are already in the old config on that machine, so nothing secret has
#       to travel; the routes are only the ones that file knows, which is the trade-off.
# HOW:  sudo bash scripts/client-rebuild-linux.sh [SERVICE]
#       Old unit and config are kept next to the originals (.bak-<time>). Exit 1 with a
#       sentence on any failure; the service is only touched after the new config passes
#       `sing-box check`.

set -euo pipefail
SERVICE="${1:-hashi-vpn}"
SING_BOX_VERSION="1.14.9"
SHA256_LINUX_AMD64="24cadd90f6907ea0c5786a7dd61a3bfc1aa6b6fd0c4455fcf8737b57f6018f33"
SHA256_LINUX_ARM64="4b5430e10694163a03abe0781213a4e1d9120394c21b65edcd6337d1b3a0d505"
DIR=/usr/local/lib/hashi-vpn

die() { echo "client-rebuild-linux: $1" >&2; exit 1; }
[ "$(id -u)" -eq 0 ] || die "run it with sudo"
command -v python3 >/dev/null || die "python3 is needed to read the old config"
systemctl cat "$SERVICE" >/dev/null 2>&1 || die "there is no systemd service called $SERVICE"

EXEC=$(systemctl show -p ExecStart --value "$SERVICE" | sed -n 's/.*argv\[\]=\([^;]*\);.*/\1/p')
OLD_CFG=$(printf '%s\n' "$EXEC" | awk '{for (i = 1; i < NF; i++) if ($i == "-c" || $i == "--config") print $(i + 1)}')
[ -n "$OLD_CFG" ] && [ -r "$OLD_CFG" ] || die "could not find the old config (ExecStart: $EXEC)"
echo "old config: $OLD_CFG"

case "$(uname -m)" in
  x86_64)  ARCH=linux-amd64; EXPECTED="$SHA256_LINUX_AMD64" ;;
  aarch64) ARCH=linux-arm64; EXPECTED="$SHA256_LINUX_ARM64" ;;
  *) die "unsupported CPU $(uname -m)" ;;
esac
WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT
NAME="sing-box-$SING_BOX_VERSION-$ARCH"
echo "downloading sing-box $SING_BOX_VERSION..."
curl -fsSL --retry 3 --max-time 120 -o "$WORK/sb.tgz" \
  "https://github.com/SagerNet/sing-box/releases/download/v$SING_BOX_VERSION/$NAME.tar.gz" \
  || die "could not download sing-box from GitHub"
[ "$(sha256sum "$WORK/sb.tgz" | cut -d' ' -f1)" = "$EXPECTED" ] || die "checksum mismatch - refusing to install"
tar -xzf "$WORK/sb.tgz" -C "$WORK"
NEW_SB="$WORK/$NAME/sing-box"

umask 077
python3 - "$OLD_CFG" "$WORK/config.json" <<'PY' || die "the old config holds no VLESS route to rebuild from"
import json, sys, re
old = json.load(open(sys.argv[1]))
outs, tags, ips, names = [], [], [], []
for o in old.get("outbounds", []):
    if o.get("type") != "vless" or not o.get("server"):
        continue
    tls = o.get("tls", {}) or {}
    reality = tls.get("reality", {}) or {}
    tag = f'{o.get("tag") or o["server"]}'
    if tag in tags:
        tag = f'{tag}:{o.get("server_port")}'
    outs.append({
        "type": "vless", "tag": tag, "server": o["server"], "server_port": o["server_port"],
        "uuid": o["uuid"], "flow": o.get("flow", ""), "domain_resolver": "bootstrap",
        "tls": {"enabled": True, "server_name": tls.get("server_name", ""),
                "utls": {"enabled": True, "fingerprint": (tls.get("utls") or {}).get("fingerprint", "chrome")},
                "reality": {"enabled": True, "public_key": reality.get("public_key", ""),
                            "short_id": reality.get("short_id", "")}},
    })
    tags.append(tag)
    (ips if re.fullmatch(r"[0-9.]+", o["server"]) else names).append(o["server"])
if not outs:
    sys.exit(1)
rules = [{"action": "sniff"}, {"protocol": "dns", "action": "hijack-dns"},
         {"ip_is_private": True, "outbound": "direct"}]
if ips:
    rules.append({"ip_cidr": [f"{i}/32" for i in sorted(set(ips))], "outbound": "direct"})
if names:
    rules.append({"domain": sorted(set(names)), "outbound": "direct"})
cfg = {
    "log": {"level": "warn"},
    # "bootstrap" is a plain resolver sing-box dials itself, outside the tunnel. Not the
    # "local" (system) resolver: on a systemd-resolved host the system's upstream query
    # re-enters the tunnel, is hijacked back to sing-box, and the servers' own names never
    # resolve - measured on the owner's desktop as "exchange failed" for every name.
    "dns": {"servers": [{"type": "https", "tag": "remote", "server": "1.1.1.1", "detour": "auto"},
                        {"type": "udp", "tag": "bootstrap", "server": "1.1.1.1"}],
            "rules": ([{"domain": sorted(set(names)), "server": "bootstrap"}] if names else []),
            "final": "remote", "strategy": "ipv4_only"},
    "inbounds": [{"type": "tun", "tag": "tun-in", "address": ["172.19.0.1/30"], "mtu": 1400,
                  "auto_route": True, "strict_route": True, "stack": "system"}],
    "outbounds": [{"type": "urltest", "tag": "auto", "outbounds": tags,
                   "url": "https://www.gstatic.com/generate_204", "interval": "30s", "tolerance": 100}]
                 + outs + [{"type": "direct", "tag": "direct"}],
    "route": {"rules": rules, "final": "auto", "auto_detect_interface": True,
              "default_domain_resolver": "bootstrap"},
    "experimental": {"clash_api": {"external_controller": "127.0.0.1:19090"}},
}
json.dump(cfg, open(sys.argv[2], "w"), indent=1)
print("routes found:", ", ".join(f'{o["tag"]} ({o["server"]}:{o["server_port"]})' for o in outs))
PY
"$NEW_SB" check -c "$WORK/config.json" || die "sing-box rejected the rebuilt config - nothing was changed"
echo "new config OK"

STAMP=$(date +%Y%m%d%H%M%S)
UNIT=$(systemctl show -p FragmentPath --value "$SERVICE")
systemctl stop "$SERVICE" || true
# A drop-in that sets ExecStart outranks the unit file written below, and a sing-box
# started by hand keeps the TUN device: either one leaves the OLD config running behind a
# service that reports "active" - which is what happened on the owner's desktop. Both are
# moved aside or stopped here; the drop-ins are kept as .bak files, not deleted.
for d in $(systemctl show -p DropInPaths --value "$SERVICE"); do
  grep -q '^ExecStart' "$d" 2>/dev/null && { mv "$d" "$d.bak-$STAMP"; echo "moved aside drop-in $d"; }
done
pkill -f 'sing-box run' 2>/dev/null && { echo "stopped a sing-box started outside the service"; sleep 2; }
[ -f "$UNIT" ] && cp -p "$UNIT" "$UNIT.bak-$STAMP"
cp -p "$OLD_CFG" "$OLD_CFG.bak-$STAMP"
install -d -m 700 "$DIR"
install -m 755 "$NEW_SB" "$DIR/sing-box"
install -m 600 "$WORK/config.json" "$DIR/config.json"
cat > "/etc/systemd/system/$SERVICE.service" <<UNIT
[Unit]
Description=hashi VPN (sing-box TUN, rebuilt from the old config)
After=network-online.target
Wants=network-online.target

[Service]
ExecStart=$DIR/sing-box run -c $DIR/config.json
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
RUNNING=$(systemctl show -p ExecStart --value "$SERVICE" | sed -n 's/.*argv\[\]=\([^;]*\);.*/\1/p')
case "$RUNNING" in "$DIR/sing-box run -c $DIR/config.json"*) ;; *) die "systemd still starts something else: $RUNNING";; esac
systemctl start "$SERVICE"
sleep 20
systemctl is-active --quiet "$SERVICE" || { journalctl -u "$SERVICE" -n 20 --no-pager; die "$SERVICE did not start; old unit kept at $UNIT.bak-$STAMP"; }
echo
echo "================ RESULT ================"
python3 - "$DIR/config.json" <<'PY2'
import json, sys, urllib.request, urllib.parse
cfg = json.load(open(sys.argv[1]))
for o in cfg["outbounds"]:
    if o.get("type") != "vless":
        continue
    q = urllib.parse.quote(o["tag"], safe="")
    try:
        d = json.load(urllib.request.urlopen(f"http://127.0.0.1:19090/proxies/{q}/delay?timeout=8000&url=https%3A%2F%2Fwww.gstatic.com%2Fgenerate_204", timeout=12))["delay"]
        print(f"{o['server']}:{o['server_port']} OK")
    except Exception as e:
        print(f"{o['server']}:{o['server_port']} FAIL {str(e)[:60]}")
PY2
EXIT_IP=$(curl -s -m 10 https://api.ipify.org || true)
echo "exit-ip: ${EXIT_IP:-NONE - not working}"
