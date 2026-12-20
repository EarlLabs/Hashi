#!/bin/bash
# Run only inside a fresh Linux network namespace with stock caddy on PATH.
set -eu
python3 - <<'CHECK_NAMESPACE'
import json
import subprocess

def ip(*args):
    return json.loads(subprocess.check_output(["ip", "-j", *args]))

if any(link["ifname"] != "lo" and "UP" in link["flags"] for link in ip("link", "show")):
    raise SystemExit("smoke requires loopback-only connectivity")
for family in ("-4", "-6"):
    for route in ip(family, "route", "show", "table", "all"):
        if route.get("dev") != "lo" or route.get("gateway") or route.get("nexthops"):
            raise SystemExit("smoke requires an isolated routing table")
CHECK_NAMESPACE
ip link set lo up
caddy version | grep -q '^v2\.8\.4\([[:space:]]\|$\)'
repo=$(pwd)
tmp=$(mktemp -d)
cd "$tmp"
export HOME="$tmp" XDG_CONFIG_HOME="$tmp/config" XDG_DATA_HOME="$tmp/data"
export HASHI_PUBLIC_HOST=sub.example.test HASHI_PRIVATE_HOST=127.0.0.2
export HASHI_PRIVATE_PORT=9443 HASHI_PUBLIC_TLS=internal CADDY_ACME_EMAIL=test@example.test
export NO_PROXY='*' no_proxy='*'
trap 'kill ${pid:-} ${upstream:-} 2>/dev/null || true; cd /; rm -rf "$tmp"' EXIT
umask 077
for ca in issuer other; do
    openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj "/CN=$ca" \
        -addext "basicConstraints=critical,CA:TRUE" -keyout "$ca.key" -out "$ca.pem" 2>/dev/null
done
for device in active spare foreign; do
    ca=issuer
    [ "$device" != foreign ] || ca=other
    openssl req -new -newkey rsa:2048 -nodes -subj "/CN=$device" \
        -keyout "$device.key" -out request 2>/dev/null
    openssl x509 -req -in request -CA "$ca.pem" -CAkey "$ca.key" -CAcreateserial \
        -days 1 -out "$device.pem" 2>/dev/null
done
mkdir sub panel
echo delivery > sub/sample
echo login > panel/login
python3 -m http.server 8000 --bind 127.0.0.1 > upstream.log 2>&1 &
upstream=$!
# Only replace the Compose upstream address for this standalone fixture.
mkdir fixture
cp "$repo/deploy/caddy/panel_policy.py" fixture/
sed -e 's/control:8000/127.0.0.1:8000/g' -e '/^{$/a\
    skip_install_trust
' "$repo/deploy/caddy/Caddyfile" > fixture/Caddyfile
sed -i 's/control:8000/127.0.0.1:8000/g' fixture/panel_policy.py
caddy run --config fixture/Caddyfile --adapter caddyfile >caddy.log 2>&1 &
pid=$!
for i in $(seq 1 50); do
    curl -fsS http://127.0.0.1:2019/config/ >loaded 2>/dev/null && break
    sleep .1
done
fetch() { curl -kfsS --resolve "$1:443:127.0.0.1" "https://$1/$2" "${@:3}"; }
public() {
    [ "$(fetch sub.example.test sub/sample)" = delivery ]
    openssl s_client -connect 127.0.0.1:443 -servername sub.example.test -msg </dev/null >trace 2>&1
    ! grep -q CertificateRequest trace || exit 1
    [ "$(curl -kfsS https://127.0.0.2:9443/panel/login)" = login ]
    [ "$(curl -kfsS https://127.0.0.1:9443/panel/login)" = login ]
}
public
host=panel.example.test
load() {
    rm -f candidate.json
    python3 fixture/panel_policy.py "$host" issuer.pem candidate.json "$@"
    caddy reload --config candidate.json >/dev/null 2>&1
    curl -fsS http://127.0.0.1:2019/config/ >loaded
    python3 -c 'import json; assert json.load(open("loaded")) == json.load(open("candidate.json"))'
    python3 -c 'import json; assert json.load(open("loaded"))["apps"]["tls"]["session_tickets"]["disabled"] is True'
}
deny() {
    before=$(wc -l < upstream.log)
    if fetch "$host" panel/login "$@" > /dev/null 2>error; then exit 1; else rc=$?; fi
    case "$rc" in 35|56) ;; *) exit 1 ;; esac
    [ "$before" = "$(wc -l < upstream.log)" ]
}
load
deny --cert active.pem --key active.key
load --leaf active.pem --leaf foreign.pem
public
[ "$(fetch "$host" panel/login --cert active.pem --key active.key)" = login ]
deny
deny --cert spare.pem --key spare.key
deny --cert foreign.pem --key foreign.key
status=$(curl -ksS --resolve sub.example.test:443:127.0.0.1 -H "Host: $host" \
    -o /dev/null -w '%{http_code}' https://sub.example.test/panel/login)
[ "$status" = 421 ]
# Invalid candidates must leave both the output path and the running policy untouched.
reject_candidate() {
    if python3 fixture/panel_policy.py "$host" "$1" rejected.json "${@:2}"         >/dev/null 2>&1; then exit 1; fi
    [ ! -e rejected.json ]
    curl -fsS http://127.0.0.1:2019/config/ | cmp - loaded
}
mkdir replaceable
cp issuer.pem replaceable/issuer.pem
chmod 0770 replaceable
reject_candidate replaceable/issuer.pem
reject_candidate active.pem
reject_candidate issuer.pem --leaf issuer.key
load --leaf spare.pem
deny --cert active.pem --key active.key
[ "$(fetch "$host" panel/login --cert spare.pem --key spare.key)" = login ]
public
echo 'Panel policy smoke passed'

# Exercise the issuer CLI against the same loopback Caddy. Substitute only
# Compose exec and its read-only mount with namespace-local equivalents.
mkdir -p cli/deploy/caddy issuer-state public-policy bin
cp fixture/{Caddyfile,panel_policy.py} "$repo/deploy/caddy/panel_devices.py" cli/deploy/caddy/
export FIXTURE_POLICY="$tmp/public-policy/current.json"
cat >bin/docker <<'SHIM'
#!/bin/sh
set -eu
while [ "$1" != exec ]; do shift; done
shift
[ "$1" = -T ] && [ "$2" = caddy ] || exit 1
shift 2
case "$1" in
    caddy) exec "$@" ;;
    cat) exec cat "$FIXTURE_POLICY" ;;
    wget) exec curl -fsS http://127.0.0.1:2019/config/ ;;
    *) exit 1 ;;
esac
SHIM
chmod 700 bin/docker
export PATH="$tmp/bin:$PATH"
devices() {
    python3 cli/deploy/caddy/panel_devices.py --state "$tmp/issuer-state" \
        --policy "$tmp/public-policy" --hostname "$host" --env-file fixture.env "$@"
}
caddy reload --config fixture/Caddyfile --adapter caddyfile >/dev/null 2>&1
devices prepare
public
kill "$pid"
wait "$pid" || [ "$?" = 143 ]
caddy run --config "$FIXTURE_POLICY" >overlay.log 2>&1 &
pid=$!
for i in $(seq 1 50); do
    devices status >/dev/null 2>&1 && break
    sleep .1
done
devices status
deny
for name in phone mac; do
    openssl rand -hex 32 >bundle.pass
    devices issue "$name" --password-stdin <bundle.pass
    openssl pkcs12 -in "issuer-state/device-$name/identity.p12" -passin stdin \
        -nodes -out "$name.identity" <bundle.pass 2>/dev/null
    [ "$(fetch "$host" panel/login --cert "$name.identity")" = login ]
done
devices revoke phone
deny --cert phone.identity
[ "$(fetch "$host" panel/login --cert mac.identity)" = login ]
devices revoke mac
deny --cert mac.identity
public
echo 'Panel device lifecycle smoke passed'
