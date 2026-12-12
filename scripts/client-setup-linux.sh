#!/usr/bin/env bash
# WHAT: sets up one Linux machine to use hashi through sing-box in TUN mode, as a systemd
#       service (`hashi-vpn` by default): installs a pinned sing-box, a runner that builds
#       its config from the person's subscription at every start, and the unit. Replaces
#       an existing unit of the same name, keeping a copy of it.
# WHY:  the Linux twin of scripts/client-setup-macos.sh, written when a hand-made service
#       on the owner's desktop stopped connecting after the nodes moved to Xray 26.11.9
#       (2026-12-12): its config named routes by hand, and a route that one network cuts or
#       a node that moves is then a dead client. Here every route in the subscription goes
#       into one sing-box `urltest` group that re-measures them every 30 s and uses the
#       fastest that answers, and the list is re-read from the subscription at each start,
#       so nodes stay data on the client too. The config builder is the macOS runner's,
#       copied rather than sourced: that file's runner is a heredoc meant for a Mac, and a
#       change there must not silently change what a Linux client runs.
# HOW:  sudo bash scripts/client-setup-linux.sh --subscription URL [--service NAME]
#             install (or reinstall) and start the service
#       sudo bash scripts/client-setup-linux.sh --subscription URL --check
#             download sing-box, build the config, validate it, change nothing else
#       Exit 1 with a sentence on any failure.

set -euo pipefail

SING_BOX_VERSION="1.14.9"
SHA256_LINUX_AMD64="24cadd90f6907ea0c5786a7dd61a3bfc1aa6b6fd0c4455fcf8737b57f6018f33"
SHA256_LINUX_ARM64="4b5430e10694163a03abe0781213a4e1d9120394c21b65edcd6337d1b3a0d505"
HOME_DIR=/usr/local/lib/hashi-vpn

die() { echo "client-setup-linux: $1" >&2; exit 1; }

SUB_URL=""; SERVICE=hashi-vpn; CHECK=""
while [ $# -gt 0 ]; do
  case "$1" in
    --subscription) [ $# -ge 2 ] || die "--subscription needs a URL"; SUB_URL="$2"; shift 2 ;;
    --service)      [ $# -ge 2 ] || die "--service needs a name"; SERVICE="$2"; shift 2 ;;
    --check)        CHECK=1; shift ;;
    *) die "unknown argument: $1" ;;
  esac
done
case "$SUB_URL" in https://*/*) ;; *) die "pass --subscription with the person's https:// subscription URL" ;; esac
case "$SUB_URL" in *[[:space:]\"\'\\]*) die "--subscription contains a character a URL never holds" ;; esac
printf '%s' "$SERVICE" | grep -Eq '^[A-Za-z0-9_.-]+$' || die "--service must be a plain unit name"
[ "$(uname -s)" = Linux ] || die "this is for Linux; on a Mac use scripts/client-setup-macos.sh"
[ "$(id -u)" -eq 0 ] || die "run it with sudo: it installs a system service"

case "$(uname -m)" in
  x86_64)  ARCH=linux-amd64; EXPECTED="$SHA256_LINUX_AMD64" ;;
  aarch64) ARCH=linux-arm64; EXPECTED="$SHA256_LINUX_ARM64" ;;
  *) die "unsupported CPU $(uname -m)" ;;
esac

WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT
NAME="sing-box-$SING_BOX_VERSION-$ARCH"
curl -fsSL --retry 3 -o "$WORK/sb.tgz" \
  "https://github.com/SagerNet/sing-box/releases/download/v$SING_BOX_VERSION/$NAME.tar.gz" \
  || die "could not download sing-box $SING_BOX_VERSION"
DIGEST=$(sha256sum "$WORK/sb.tgz" | cut -d' ' -f1)
[ "$DIGEST" = "$EXPECTED" ] || die "checksum mismatch for $NAME: got $DIGEST - refusing to install"
tar -xzf "$WORK/sb.tgz" -C "$WORK"
NEW_SB="$WORK/$NAME/sing-box"

# ---------------------------------------------------------------- the runner
runner() {
cat <<'RUNNER'
#!/bin/bash
# hashi VPN runner for Linux - installed by scripts/client-setup-linux.sh; systemd runs it.
# Builds the sing-box config from the subscription at every start; if the subscription
# cannot be fetched it starts from the last config that worked.
SUB_URL="__SUBSCRIPTION__"
DIRECT_SUFFIXES=""
DIR=/usr/local/lib/hashi-vpn
SB=$DIR/sing-box
field() { printf '%s' "$1" | tr '&' '\n' | sed -n "s/^$2=//p" | head -1; }

build_config() {   # build_config <base64 subscription> -> JSON on stdout, summary on stderr
  local s="$1" lines outs="" tags="" ips="" iprule="" sfx="" sfxdns="" sfxroute="" l frag name body uuid rest hostport query host port tag domains
  while [ $(( ${#s} % 4 )) -ne 0 ]; do s="$s="; done
  lines=$(printf '%s' "$s" | base64 --decode 2>/dev/null | tr -d '\r' | grep '^vless://')
  [ -n "$lines" ] || { echo "no route in the subscription" >&2; return 1; }
  domains="\"$(printf '%s' "$SUB_URL" | sed -E 's#^https?://([^/:]+).*#\1#')\""
  while IFS= read -r l; do
    frag=""; case "$l" in *'#'*) frag=${l##*#};; esac
    body=${l#vless://}; body=${body%%#*}
    uuid=${body%%@*}; rest=${body#*@}
    hostport=${rest%%\?*}; query=${rest#*\?}
    host=${hostport%:*}; port=${hostport##*:}
    # The route's node name, from a fragment like "Amsterdam%20%C2%B7%20leaf-ams2".
    name=${frag##*%C2%B7%20}; { [ -n "$name" ] && [ "$name" != "$frag" ]; } || name=$host
    tag="$name:$port"
    flow=$(field "$query" flow); fp=$(field "$query" fp)
    outs="$outs$(printf '{"type":"vless","tag":"%s","server":"%s","server_port":%s,"uuid":"%s","flow":"%s","domain_resolver":"local","tls":{"enabled":true,"server_name":"%s","utls":{"enabled":true,"fingerprint":"%s"},"reality":{"enabled":true,"public_key":"%s","short_id":"%s"}}},' \
      "$tag" "$host" "$port" "$uuid" "$flow" "$(field "$query" sni)" "${fp:-chrome}" "$(field "$query" pbk)" "$(field "$query" sid)")"
    tags="$tags\"$tag\","
    if printf '%s' "$host" | grep -Eq '^[0-9.]+$'; then
      case "$ips" in *"\"$host/32\""*) ;; *) ips="$ips,\"$host/32\"";; esac
    else
      case "$domains" in *"\"$host\""*) ;; *) domains="$domains,\"$host\"";; esac
    fi
  done <<< "$lines"
  ips=${ips#,}
  [ -n "$ips" ] && iprule="{\"ip_cidr\": [$ips], \"outbound\": \"direct\"},"
  for x in $DIRECT_SUFFIXES; do sfx="$sfx\"$x\","; done
  if [ -n "$sfx" ]; then
    sfxdns=",{\"domain_suffix\": [${sfx%,}], \"server\": \"local\"}"
    sfxroute=",{\"domain_suffix\": [${sfx%,}], \"outbound\": \"direct\"}"
  fi
  cat <<JSON
{
 "log": {"level": "warn"},
 "dns": {
  "servers": [{"type": "https", "tag": "remote", "server": "1.1.1.1", "detour": "auto"},
              {"type": "local", "tag": "local"}],
  "rules": [{"domain": [${domains}], "server": "local"}${sfxdns}],
  "final": "remote", "strategy": "ipv4_only"
 },
 "inbounds": [{"type": "tun", "tag": "tun-in", "address": ["172.19.0.1/30"], "mtu": 1400,
               "auto_route": true, "strict_route": true, "stack": "system"}],
 "outbounds": [
  {"type": "urltest", "tag": "auto", "outbounds": [${tags%,}],
   "url": "https://www.gstatic.com/generate_204", "interval": "30s", "tolerance": 100},
  ${outs}
  {"type": "direct", "tag": "direct"}
 ],
 "route": {
  "rules": [{"action": "sniff"},
            {"protocol": "dns", "action": "hijack-dns"},
            {"ip_is_private": true, "outbound": "direct"},
            ${iprule}
            {"domain": [${domains}], "outbound": "direct"}${sfxroute}],
  "final": "auto", "auto_detect_interface": true, "default_domain_resolver": "local"
 },
 "experimental": {"clash_api": {"external_controller": "127.0.0.1:19090"}}
}
JSON
  echo "routes: $(printf '%s' "${tags%,}" | tr -d '"' | sed 's/,/, /g')" >&2
}

if [ "${1:-}" = "--config-from" ]; then build_config "$(cat "$2")"; exit $?; fi
umask 077
SUB=$(curl -s -m 15 "$SUB_URL")
if [ -n "$SUB" ] && build_config "$SUB" > "$DIR/config.json.new" && "$SB" check -c "$DIR/config.json.new"; then
  mv "$DIR/config.json.new" "$DIR/config.json"
else
  rm -f "$DIR/config.json.new"
  [ -s "$DIR/config.json" ] || { echo "could not fetch the subscription and no saved config exists"; exit 1; }
  echo "could not refresh the config - using the last saved one"
fi
exec "$SB" run -c "$DIR/config.json"
RUNNER
}

filled_runner() { runner | sed "s#__SUBSCRIPTION__#$SUB_URL#"; }

filled_runner > "$WORK/run.sh"
SUB=$(curl -s -m 15 "$SUB_URL") || true
[ -n "$SUB" ] || die "could not fetch the subscription from this machine (is another VPN up, or is the link revoked?)"
printf '%s' "$SUB" > "$WORK/sub.b64"
bash "$WORK/run.sh" --config-from "$WORK/sub.b64" > "$WORK/config.json" || die "the subscription holds no route this runner understands"
"$NEW_SB" check -c "$WORK/config.json" || die "sing-box rejected the built config"
echo "config OK"
[ -n "$CHECK" ] && exit 0

if systemctl cat "$SERVICE" >/dev/null 2>&1; then
  systemctl stop "$SERVICE" || true
  UNIT=$(systemctl show -p FragmentPath --value "$SERVICE")
  [ -n "$UNIT" ] && [ -f "$UNIT" ] && cp -p "$UNIT" "$UNIT.bak-$(date +%Y%m%d%H%M%S)" && echo "old unit kept at $UNIT.bak-*"
fi
install -d -m 700 "$HOME_DIR"
install -m 755 "$NEW_SB" "$HOME_DIR/sing-box"
install -m 700 "$WORK/run.sh" "$HOME_DIR/run.sh"
install -m 600 "$WORK/config.json" "$HOME_DIR/config.json"
cat > "/etc/systemd/system/$SERVICE.service" <<UNIT
[Unit]
Description=hashi VPN (sing-box TUN, routes from the subscription)
After=network-online.target
Wants=network-online.target

[Service]
ExecStart=$HOME_DIR/run.sh
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl start "$SERVICE"
sleep 8
systemctl is-active --quiet "$SERVICE" || { journalctl -u "$SERVICE" -n 30 --no-pager; die "$SERVICE did not start"; }
NOW=$(curl -s -m 3 http://127.0.0.1:19090/proxies/auto | sed -n 's/.*"now":"\([^"]*\)".*/\1/p')
echo "$SERVICE is running sing-box $SING_BOX_VERSION; route in use: ${NOW:-measuring, ask again in 30 s}"
echo "which route:  curl -s http://127.0.0.1:19090/proxies/auto | grep -o '\"now\":\"[^\"]*\"'"
echo "stop / start: sudo systemctl stop $SERVICE  /  sudo systemctl start $SERVICE"
