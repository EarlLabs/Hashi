#!/usr/bin/env bash
# WHAT: sets up one Mac to use hashi through sing-box in TUN mode, without the Happ app's
#       own tunnel: installs ~/hashi-vpn.sh (the runner) and four zsh commands — vpnon,
#       vpnoff, vpnwhich, vpnuse. Or, with --bundle, writes a ready-to-send copy of itself with one
#       person's subscription inside, which that person runs with no arguments.
# WHY:  on the owner's and Adel's Macs on 2026-11-19/20, Happ's tunnel carried nothing while
#       sing-box on the same network, with the same routes, passed every check. Two facts
#       about the network shaped the runner:
#       1. ONE ROUTE AT A TIME GETS CUT. Russian networks cut the port a route is used on
#          for a minute or two after VPN traffic, and some routes are dead from Russia
#          altogether. So every route in the subscription goes into one sing-box `urltest`
#          group that re-measures them every 30 s and uses the fastest that answers; a dead
#          route is simply never picked. The list is read from the subscription at every
#          start, never written here — a node added or removed reaches the Mac at its next
#          vpnon with nothing to reinstall, which is the charter's "nodes are data" seen
#          from the client.
#       2. THE WAY BACK TO HASHI IS CUT. Traffic leaves through a leaf abroad, and the path
#          from there to a Russian-hosted subscription endpoint can be blocked, so hashi's
#          own hosts (the subscription's and every route's) bypass the tunnel.
#       Destinations that should never enter the tunnel (`--direct-suffix ru`, for example)
#       are the operator's per-person choice and have no default here: a suffix written
#       into this file would be a country hardcoded into the project.
#       sing-box is the copy that ships inside Happ, so the person installs one App Store app
#       and nothing else; `/usr/bin/python3` is deliberately not used, because on a Mac
#       without developer tools it opens an installer dialog instead of running.
# HOW:  scripts/client-setup-macos.sh --subscription-stdin [--direct-suffix SUFFIX]...
#             read the HTTPS subscription URL from stdin (for example a password manager)
#       scripts/client-setup-macos.sh --subscription URL [--direct-suffix SUFFIX]...
#             install for the macOS account running it
#       scripts/client-setup-macos.sh --subscription URL [--direct-suffix SUFFIX]... --bundle FILE
#             write FILE (mode 600, it holds a bearer credential) to send to that person;
#             they run `bash FILE`. Refused inside this repository.
#       scripts/client-setup-macos.sh --subscription URL [...] --print-runner
#             print the runner that would be installed, and change nothing
#       Unknown argument: exit 2. Missing or malformed value: exit 1 with a sentence.

set -euo pipefail

# Filled in by --bundle and by nothing else; empty in the repository.
BUNDLED_SUBSCRIPTION=""
BUNDLED_DIRECT_SUFFIXES=""

# Client-side choices, not fleet data — none of them names a node, a provider or a country.
SING_BOX=/Applications/Happ.app/Contents/MacOS/tun/sing-box

die()   { echo "client-setup-macos: $1" >&2; exit "${2:-1}"; }
usage() { sed -n '/^# HOW:/,/^# *Unknown argument/p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2; }
# Checked per argument, before it joins the space-separated list: checked after, a value
# with a space in it ("exa mple") would split into two valid-looking suffixes.
valid_suffix() {
  printf '%s' "$1" | grep -Eq '^[a-z0-9-]+(\.[a-z0-9-]+)*$' \
    || die "--direct-suffix '$1' is not a domain suffix (lowercase; punycode for a non-Latin one, e.g. xn--example)"
}

SUBSCRIPTION="$BUNDLED_SUBSCRIPTION"
DIRECT_SUFFIXES="$BUNDLED_DIRECT_SUFFIXES"
BUNDLE=""
PRINT_RUNNER=""
while [ $# -gt 0 ]; do
  case "$1" in
    --subscription-stdin) SUBSCRIPTION=""
                          IFS= read -r SUBSCRIPTION || [ -n "$SUBSCRIPTION" ] || die "missing subscription"
                          shift ;;
    --subscription)  [ $# -ge 2 ] || die "--subscription needs a URL"; SUBSCRIPTION="$2"; shift 2 ;;
    --direct-suffix) [ $# -ge 2 ] || die "--direct-suffix needs a domain suffix"; valid_suffix "$2"
                     DIRECT_SUFFIXES="${DIRECT_SUFFIXES:+$DIRECT_SUFFIXES }$2"; shift 2 ;;
    --bundle)        [ $# -ge 2 ] || die "--bundle needs a file path"; BUNDLE="$2"; shift 2 ;;
    --print-runner)  PRINT_RUNNER=1; shift ;;
    *)               echo "client-setup-macos: unknown argument" >&2; usage ;;
  esac
done

[ -n "$SUBSCRIPTION" ] || die "pass --subscription with the person's subscription URL (it is never defaulted)"
case "$SUBSCRIPTION" in
  https://*/*) ;;
  *) die "--subscription must be an https:// URL" ;;
esac
case "$SUBSCRIPTION" in
  *'$'*|*'`'*|*[[:cntrl:][:space:]\"\'\\]*) die "--subscription contains a character a URL never holds" ;;
esac
for s in $DIRECT_SUFFIXES; do valid_suffix "$s"; done   # a bundle's baked-in list, too

# ---------------------------------------------------------------- --bundle
if [ -n "$BUNDLE" ]; then
  repo=$(cd "$(dirname "$0")/.." && pwd -P)
  dir=$(cd "$(dirname "$BUNDLE")" 2>/dev/null && pwd -P) || die "the folder for --bundle does not exist: $(dirname "$BUNDLE")"
  case "$dir/" in
    "$repo"/*) die "refusing to write a subscription (a bearer credential) inside the repository: $BUNDLE" ;;
  esac
  out="$dir/$(basename "$BUNDLE")"
  ( umask 077
    while IFS= read -r line || [ -n "$line" ]; do
      case "$line" in
        'BUNDLED_SUBSCRIPTION=""')    printf 'BUNDLED_SUBSCRIPTION="%s"\n' "$SUBSCRIPTION" ;;
        'BUNDLED_DIRECT_SUFFIXES=""') printf 'BUNDLED_DIRECT_SUFFIXES="%s"\n' "$DIRECT_SUFFIXES" ;;
        *) printf '%s\n' "$line" ;;
      esac
    done < "$0" > "$out" )
  chmod 600 "$out"
  echo "wrote $out — it holds this person's subscription; send it to them only."
  echo "they run, in Terminal:  bash ~/Downloads/$(basename "$out")"
  echo "then, in a new Terminal window, disconnect Happ and type:  vpnon"
  exit 0
fi

# ---------------------------------------------------------------- the runner
# Written to ~/hashi-vpn.sh with the two placeholders filled. Kept as a function that
# prints a quoted heredoc rather than a $(...) capture: bash 3.2, the macOS default,
# misparses `case` patterns inside a command substitution.
runner() {
cat <<'RUNNER'
#!/bin/bash
# hashi VPN for macOS without Happ's tunnel — installed by scripts/client-setup-macos.sh.
#   sudo bash ~/hashi-vpn.sh                 connect (vpnon does this in the background)
#   sudo bash ~/hashi-vpn.sh ROUTE           connect pinned to one route: a tag or a unique
#                                            part of one ("8443", "leaf-ams2:443", "xhttp")
#   bash ~/hashi-vpn.sh --check              build the config from the subscription and validate it
#   sudo bash ~/hashi-vpn.sh --sing-box [ROUTE]   sing-box speaks VLESS itself instead of Xray
#   bash ~/hashi-vpn.sh --check              build the configs from the subscription and validate them
#   bash ~/hashi-vpn.sh --config-from FILE [--sing-box] [ROUTE]   print the sing-box config built
#                                            from a saved subscription
#   bash ~/hashi-vpn.sh --xray-from FILE [ROUTE]   print the Xray config built from it
# XRAY SPEAKS TO THE SERVERS, sing-box only owns the TUN. Measured on the owner's home ISP on
# 2026-12-13, same route, same minutes: Xray (Happ's core) passed 10/10 and 5/10, sing-box's own
# VLESS client 4/10 and 1/10 — that network's filter recognises sing-box's handshake far more
# often. So each route is an Xray SOCKS port on loopback, sing-box's outbound for that route is
# a SOCKS hop to it, and Xray's own sockets go straight out (a process rule), never back into
# the TUN. Everything above the outbounds — auto, pick, vpnuse — is unchanged. --sing-box keeps
# the old single-process path for a Mac without Happ's Xray.
# An XHTTP route (`type=xhttp`, M45) is rendered for Xray with its path and mode; sing-box
# has no XHTTP client, so --sing-box leaves those routes out and says which.
# Names that go direct (hashi's own hosts, the direct suffixes) are resolved by the network's
# own DHCP-given server, asked straight over the interface: a "local" (system resolver) server
# sends the query to mDNSResponder, whose packet comes back into the TUN and is hijacked to
# "local" again — on 2026-12-13 every .ru and Apple name timed out that way.
# Every route in the subscription goes into one "auto" group that uses the fastest one that
# answers; hashi's own hosts and the direct suffixes bypass the tunnel. Traffic leaves through
# a "pick" selector holding "auto" and every route by name: auto alone kept a dying route for
# a minute on 2026-12-13 with no way to leave it, so the person can pin one, at start or live
# through the clash API (vpnuse).

SUB_URL="__SUBSCRIPTION__"
DIRECT_SUFFIXES="__DIRECT_SUFFIXES__"
SB=/Applications/Happ.app/Contents/MacOS/tun/sing-box
XRAY=/Applications/Happ.app/Contents/MacOS/core/xray
XPORT0=54160    # route N listens as Xray SOCKS on 127.0.0.1:(XPORT0+N)
PICK=""         # the route to pin, from the arguments; empty = auto
ENGINE=xray     # who speaks VLESS: xray, or sing-box with --sing-box

parse_args() {  # [--sing-box] [ROUTE] — returns 2 on an unknown option
  while [ $# -gt 0 ]; do
    case "$1" in
      --sing-box) ENGINE=sing-box ;;
      -*) echo "unknown option" >&2; return 2 ;;
      *) PICK="$1" ;;
    esac
    shift
  done
}

field() { printf '%s' "$1" | tr '&' '\n' | sed -n "s/^$2=//p" | head -1; }
# A query value percent-decoded: an XHTTP route's path arrives as %2F...; bash 3.2's printf
# %b reads \xHH, so every % becomes \x.
unpct() { printf '%b' "${1//%/\\x}"; }

build_config() {   # build_config <base64 subscription> [xray config file] -> sing-box JSON on stdout
  local s="$1" xfile="${2:-/dev/null}" i=0 xport xin="" xout="" xrule="" procrule="" lines outs="" tags="" ips="" iprule="" sfx="" sfxdns="" sfxroute="" l frag name body uuid rest hostport query host port tag domains net stream xmode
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
    flow=$(field "$query" flow); fp=$(field "$query" fp); net=$(field "$query" type)
    # The tag names the stream when it is not plain TCP ("entry-ru:443/xhttp"), so a route
    # can be picked by its kind - `vpnon xhttp` - and not only by node and port, which two
    # routes can share across nodes (three of today's end in ":443").
    tag="$name:$port"; case "$net" in ''|tcp) ;; *) tag="$tag/$net";; esac
    # XHTTP (M45) is Xray's alone: sing-box has no client for it, so under --sing-box such a
    # route is left out, said once, and the rest still connect.
    if [ "$net" = xhttp ] && [ "$ENGINE" != xray ]; then
      echo "skipped $tag: XHTTP needs Xray - run without --sing-box to use it" >&2
      continue
    fi
    if [ "$ENGINE" = xray ]; then
      xport=$((XPORT0 + i))
      outs="$outs$(printf '{"type":"socks","tag":"%s","server":"127.0.0.1","server_port":%s,"version":"5"},' "$tag" "$xport")"
      xin="$xin$(printf '{"tag":"in-%s","listen":"127.0.0.1","port":%s,"protocol":"socks","settings":{"udp":true,"auth":"noauth"}},' "$i" "$xport")"
      # The stream layer is what the route's own `type` says: Reality over plain TCP, or
      # Reality carrying XHTTP with the path and mode the route gives.
      stream=$(printf '"network":"%s","security":"reality","realitySettings":{"serverName":"%s","fingerprint":"%s","publicKey":"%s","shortId":"%s"}' \
        "${net:-tcp}" "$(field "$query" sni)" "${fp:-chrome}" "$(field "$query" pbk)" "$(field "$query" sid)")
      if [ "$net" = xhttp ]; then
        xmode=$(field "$query" mode)
        stream="$stream$(printf ',"xhttpSettings":{"path":"%s","mode":"%s"}' "$(unpct "$(field "$query" path)")" "${xmode:-auto}")"
      fi
      xout="$xout$(printf '{"tag":"out-%s","protocol":"vless","settings":{"vnext":[{"address":"%s","port":%s,"users":[{"id":"%s","encryption":"none","flow":"%s"}]}]},"streamSettings":{%s}},' \
        "$i" "$host" "$port" "$uuid" "$flow" "$stream")"
      xrule="$xrule$(printf '{"type":"field","inboundTag":["in-%s"],"outboundTag":"out-%s"},' "$i" "$i")"
    else
    outs="$outs$(printf '{"type":"vless","tag":"%s","server":"%s","server_port":%s,"uuid":"%s","flow":"%s","domain_resolver":"local","tls":{"enabled":true,"server_name":"%s","utls":{"enabled":true,"fingerprint":"%s"},"reality":{"enabled":true,"public_key":"%s","short_id":"%s"}}},' \
      "$tag" "$host" "$port" "$uuid" "$flow" "$(field "$query" sni)" "${fp:-chrome}" "$(field "$query" pbk)" "$(field "$query" sid)")"
    fi
    i=$((i + 1))
    tags="$tags\"$tag\","
    if printf '%s' "$host" | grep -Eq '^[0-9.]+$'; then
      case "$ips" in *"\"$host/32\""*) ;; *) ips="$ips,\"$host/32\"";; esac
    else
      case "$domains" in *"\"$host\""*) ;; *) domains="$domains,\"$host\"";; esac
    fi
  done <<< "$lines"
  [ -n "$tags" ] || { echo "no route this engine can speak in the subscription" >&2; return 1; }
  ips=${ips#,}
  # The pinned route: an exact tag wins, otherwise the one tag containing PICK.
  local default="auto" t exact="" part="" nparts=0
  if [ -n "$PICK" ]; then
    for t in $(printf '%s' "${tags%,}" | tr -d '"' | tr ',' ' '); do
      [ "$t" = "$PICK" ] && exact=$t
      case "$t" in *"$PICK"*) part=$t; nparts=$((nparts+1));; esac
    done
    if [ -n "$exact" ]; then default=$exact
    elif [ "$nparts" -eq 1 ]; then default=$part
    else
      echo "no single route matches '$PICK'; routes: $(printf '%s' "${tags%,}" | tr -d '"' | sed 's/,/, /g')" >&2
      return 2
    fi
  fi
  [ -n "$ips" ] && iprule="{\"ip_cidr\": [$ips], \"outbound\": \"direct\"},"
  for x in $DIRECT_SUFFIXES; do sfx="$sfx\"$x\","; done
  if [ "$ENGINE" = xray ]; then
    # Access log off: this file never records who reached what (charter non-goal).
    printf '{"log":{"loglevel":"warning","access":"none"},"inbounds":[%s],"outbounds":[%s],"routing":{"rules":[%s]}}\n' \
      "${xin%,}" "${xout%,}" "${xrule%,}" > "$xfile"
    procrule="{\"process_path\": [\"$XRAY\"], \"outbound\": \"direct\"},"
  fi
  if [ -n "$sfx" ]; then
    sfxdns=",{\"domain_suffix\": [${sfx%,}], \"server\": \"local\"}"
    sfxroute=",{\"domain_suffix\": [${sfx%,}], \"outbound\": \"direct\"}"
  fi
  cat <<JSON
{
 "log": {"level": "warn"},
 "dns": {
  "servers": [{"type": "https", "tag": "remote", "server": "1.1.1.1", "detour": "pick"},
              {"type": "dhcp", "tag": "local"}],
  "rules": [{"domain": [${domains}], "server": "local"}${sfxdns}],
  "final": "remote", "strategy": "ipv4_only"
 },
 "inbounds": [{"type": "tun", "tag": "tun-in", "address": ["172.19.0.1/30"], "mtu": 1400,
               "auto_route": true, "strict_route": true, "stack": "system"}],
 "outbounds": [
  {"type": "selector", "tag": "pick", "outbounds": ["auto",${tags%,}], "default": "${default}",
   "interrupt_exist_connections": true},
  {"type": "urltest", "tag": "auto", "outbounds": [${tags%,}],
   "url": "https://www.gstatic.com/generate_204", "interval": "30s", "tolerance": 100,
   "interrupt_exist_connections": true},
  ${outs}
  {"type": "direct", "tag": "direct"}
 ],
 "route": {
  "rules": [{"action": "sniff"},
            ${procrule}
            {"protocol": "dns", "action": "hijack-dns"},
            {"ip_is_private": true, "outbound": "direct"},
            ${iprule}
            {"domain": [${domains}], "outbound": "direct"}${sfxroute}],
  "final": "pick", "auto_detect_interface": true, "default_domain_resolver": "local"
 },
 "experimental": {"clash_api": {"external_controller": "127.0.0.1:19090"}}
}
JSON
  echo "routes: $(printf '%s' "${tags%,}" | tr -d '"' | sed 's/,/, /g')" >&2
  [ "$default" = auto ] || echo "pinned to $default" >&2
}

route_usage() {
  cat <<'HELP'
hashi-vpn.sh list
hashi-vpn.sh connect [--node NAME] [--transport NAME] [--via NAME | --direct] --port PORT
hashi-vpn.sh check-all --observer URL
A node can name the exit or its entry. Transport accepts the listed name or its VLESS suffix.
Connect listens on loopback until interrupted. The observer returns its peer's IP address.
Set HASHI_SUBSCRIPTION_STDIN=1 to pipe a freshly fetched base64 document to any route command.
HASHI_XRAY can name an installed Xray executable. Use --subscription-stdin during setup.
HELP
}

route_command() {
  set -uo pipefail
  umask 077
  action=$1; shift
  node= transport= via= direct= port= observer=
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --direct) direct=1; shift; continue ;;
      --node|--transport|--via|--port|--observer) [ "$#" -ge 2 ] && [ -n "$2" ] || exit 2 ;;
      *) route_usage >&2; exit 2 ;;
    esac
    case "$1" in
      --node) node=$2 ;; --transport) transport=$2 ;; --via) via=$2 ;;
      --port) port=$2 ;; --observer) observer=$2 ;;
    esac
    shift 2
  done
  [ -z "$direct" ] || [ -z "$via" ] || exit 2
  case "$action" in
    list) [ -z "$node$transport$via$direct$port$observer" ] || { route_usage >&2; exit 2; } ;;
    connect) [ -z "$observer" ] && [[ "$port" =~ ^[1-9][0-9]{0,4}$ ]] && ((port <= 65535)) || { route_usage >&2; exit 2; } ;;
    check-all) [ -z "$node$transport$via$direct$port" ] && [[ "$observer" =~ ^https?://[^[:space:]@\"\\\\]+$ ]] || { route_usage >&2; exit 2; } ;;
  esac
  dir=$(mktemp -d) || exit 1
  child=
  stop_route() {
    if [ -n "$child" ]; then kill "$child" 2>/dev/null; wait "$child" 2>/dev/null; child=; fi
  }
  trap 'stop_route; rm -rf "$dir"' EXIT
  trap 'exit 1' HUP INT TERM
  if [ "${HASHI_SUBSCRIPTION_STDIN:-}" = 1 ]; then
    cat > "$dir/sub"
  else
    printf 'url = "%s"\n' "$SUB_URL" |
      curl -qfs --max-time 15 -K - > "$dir/sub" || { echo "subscription unavailable" >&2; exit 1; }
  fi
  perl - "$dir" "$action" "$port" "$node" "$transport" "$via" "$direct" <<'PERL' || exit 1
use strict;
use warnings;
use MIME::Base64 qw(decode_base64);
use JSON::PP;
use Encode qw(decode FB_CROAK);
use IO::Socket::INET;
my ($dir,$action,$port,$node,$transport,$via,$direct) = @ARGV;
for ($node,$transport,$via) {
    $_ = decode('UTF-8',$_);
}
sub file {
    my ($path,$mode) = @_;
    open my $fh,$mode,$path or die "route preparation failed\n";
    return $fh;
}
sub decode_field {
    my ($v) = @_;
    return undef if $v =~ /%(?![0-9a-f]{2})/i;
    $v =~ s/%([0-9a-f]{2})/chr(hex($1))/egi;
    my $text = eval { decode('UTF-8',$v,FB_CROAK) };
    return undef if !defined($text) || $text =~ /[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/;
    return $text;
}
my $sub = file("$dir/sub",'<');
my $encoded = do { local $/; <$sub> } // '';
$encoded =~ s/\s//g;
die "malformed subscription\n" unless $encoded =~ m{^[A-Za-z0-9+/]*={0,2}$};
my $index = 0;
for my $line (split /\r?\n/,decode_base64($encoded)) {
    ++$index;
    my ($body,$fragment) = split /#/,$line,2;
    my %q;
    my ($query) = $body =~ /\?(.+)$/;
    for (split /&/, $query // '') {
        my ($k,$v) = split /=/,$_,2;
        $q{$k} = decode_field($v // '');
    }
    my @meta = @q{qw(hashi_node hashi_transport hashi_via)};
    my $label = "route $index (invalid)";
    my $uri = qr{^vless://([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})
                 @(?:\[([a-f0-9:]+)\]|([a-z0-9._-]+)):(\d{1,5})\?}ix;
    my ($uuid,$ipv6,$dns,$remote) = $body =~ $uri;
    my $host = $ipv6 // $dns;
    my $unknown_path = grep { !exists $q{$_} } qw(hashi_node hashi_via hashi_transport);
    if ($unknown_path) {
        my $name = decode_field($fragment // '');
        my $type = $q{type} || 'tcp';
        my %names = (tcp=>'vless-reality', xhttp=>'vless-xhttp', ws=>'vless-ws-tls');
        $name = undef if defined($name) && ($name =~ m{://|[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}}i);
        @meta = ($q{hashi_node} || $name || "route $index", $q{hashi_transport} || $names{$type} || 'vless', '');
    }
    if (defined($uuid) && $remote && $remote <= 65535
        && !(grep { !defined } @meta) && length($meta[0]) && length($meta[1])) {
        my ($n,$t,$v) = @meta;
        $label = "$n | $t | ".($unknown_path ? "path unknown" : length($v) ? "via $v" : "direct");
        my $protocol = $t;
        $protocol =~ s/^vless-//;
        if ((!length($node) || $node eq $n || $node eq $v)
            && (!length($transport) || $transport eq $t || $transport eq $protocol)
            && (!length($via) || $via eq $v) && (!$direct || (!$unknown_path && !length($v)))) {
            close file("$dir/$index.match",'>');
        }
    }
    my $label_file = file("$dir/$index.label",'>');
    binmode $label_file, ':encoding(UTF-8)';
    print {$label_file} "$label\n";
    next if $action eq 'list' || $label eq "route $index (invalid)";
    my $network = $q{type} || 'tcp';
    my $stream = {network=>$network, security=>$q{security}};
    if (($q{security}//'') eq 'reality' && $network =~ /^(tcp|xhttp)$/ && $q{sni} && $q{pbk}) {
        $stream->{realitySettings} = {serverName=>$q{sni}, publicKey=>$q{pbk},
            fingerprint=>$q{fp} || 'chrome', shortId=>$q{sid} // ''};
        $stream->{xhttpSettings} = {path=>$q{path}, mode=>$q{mode} || 'auto'} if $network eq 'xhttp';
    } elsif (($q{security}//'') eq 'tls' && $network eq 'ws') {
        $stream->{tlsSettings} = {serverName=>$q{sni}};
        $stream->{wsSettings} = {host=>$q{host}, path=>$q{path}};
    } else { next }
    my $local = $port;
    unless ($local) {
        my $sock = IO::Socket::INET->new(LocalAddr=>'127.0.0.1',LocalPort=>0,Listen=>1)
            or next;
        $local = $sock->sockport;
    }
    my $user = {id=>$uuid,encryption=>'none',flow=>$q{flow} // ''};
    my $server = {address=>$host,port=>0+$remote,users=>[$user]};
    my $out = {protocol=>'vless',settings=>{vnext=>[$server]},streamSettings=>$stream};
    my $in = {protocol=>'socks',listen=>'127.0.0.1',port=>0+$local,settings=>{auth=>'noauth'}};
    print {file("$dir/$index.json",'>')} encode_json({log=>{loglevel=>'none'},inbounds=>[$in],outbounds=>[$out]});
    print {file("$dir/$index.port",'>')} "$local\n";
}
print {file("$dir/count",'>')} "$index\n";
PERL
  read -r count < "$dir/count"
  ((count)) || { echo "no routes in subscription" >&2; exit 1; }
  list_routes() { local i; for ((i=1;i<=count;i++)); do cat "$dir/$i.label"; done; }
  if [ "$action" = list ]; then list_routes; exit; fi
  start_route() {
    [ -s "$dir/$1.json" ] || return 1
    read -r port < "$dir/$1.port"
    # Reject an occupied port before Xray starts its listener retry loop.
    perl -MIO::Socket::INET -e '
      exit !IO::Socket::INET->new(LocalAddr=>"127.0.0.1",LocalPort=>shift,ReuseAddr=>1,Listen=>1);
    ' "$port" || return 1
    "${HASHI_XRAY:-$XRAY}" run -c "$dir/$1.json" >/dev/null 2>&1 & child=$!
    for ((attempt=0;attempt<50;attempt++)); do
      kill -0 "$child" 2>/dev/null || return 1
      if lsof -nP -a -p "$child" -iTCP:"$port" -sTCP:LISTEN -Fp 2>/dev/null | grep -Fx "p$child" >/dev/null; then
        return 0
      fi
      sleep 0.1
    done
    return 1
  }
  if [ "$action" = connect ]; then
    shopt -s nullglob
    matches=("$dir"/*.match)
    if [ "${#matches[@]}" != 1 ]; then
      echo "selection matches ${#matches[@]} routes" >&2; list_routes >&2; exit 2
    fi
    index=${matches[0]##*/}; index=${index%.match}
    start_route "$index" || { echo "route unavailable" >&2; exit 1; }
    echo "SOCKS listening on 127.0.0.1:$port"
    wait "$child"; exit $?
  fi
  failed=0
  for ((i=1;i<=count;i++)); do
    read -r label < "$dir/$i.label"
    connection=failed; traffic=failed; observed=unavailable
    if start_route "$i"; then
      if http_code=$(printf 'url = "%s"\n' "$observer" |
          curl -qfs --max-time 8 --max-filesize 128 --noproxy '' --output "$dir/exit" \
            --write-out '%{http_code}' --socks5-hostname "127.0.0.1:$port" -K -); then
        [ ! -s "$dir/exit" ] || traffic=ok
        observed=$(perl -MSocket=inet_pton,AF_INET,AF_INET6 -ne 'chomp; if (inet_pton(AF_INET,$_) || inet_pton(AF_INET6,$_)) {print; exit}' "$dir/exit")
        observed=${observed:-unavailable}
      fi
      [[ "$http_code" =~ ^[1-5][0-9][0-9]$ ]] && connection=ok
    fi
    [ "$traffic" = ok ] || failed=1
    stop_route
    printf '%s | connection=%s traffic=%s exit=%s\n' "$label" "$connection" "$traffic" "$observed"
  done
  exit "$failed"
}

case "${1:-}" in
  list|connect|check-all) route_command "$@"; exit $? ;;
  --help|-h) route_usage; exit 0 ;;
esac

case "${1:-}" in
  --config-from|--xray-from)
    mode=$1; file=${2:-}; shift 2 2>/dev/null || shift
    [ -r "$file" ] || { echo "$mode needs a readable file" >&2; exit 1; }
    parse_args "$@" || exit 2
    if [ "$mode" = --xray-from ]; then
      tdir=$(mktemp -d) || exit 1
      trap 'rm -rf "$tdir"' EXIT
      build_config "$(cat "$file")" "$tdir/xray.json" > /dev/null && cat "$tdir/xray.json"
    else build_config "$(cat "$file")"; fi
    exit $? ;;
esac

[ -x "$SB" ] || { echo "sing-box not found at $SB (is Happ installed?)"; exit 1; }
xray_ok() { [ "$ENGINE" != xray ] || [ -x "$XRAY" ] || { echo "Xray not found at $XRAY (is Happ installed?) - run with --sing-box"; return 1; }; }

if [ "${1:-}" = "--check" ]; then
  xray_ok || exit 1
  # Xray picks a config's format from its extension and refuses a file without ".json".
  tdir=$(mktemp -d -t hashi-vpn); tmp="$tdir/config.json"; xtmp="$tdir/xray.json"
  SUB=$(printf 'url = "%s"\n' "$SUB_URL" | curl -qfsS -m 15 -K - 2>/dev/null)
  [ -n "$SUB" ] || { echo "could not fetch the subscription"; rm -rf "$tdir"; exit 1; }
  build_config "$SUB" "$xtmp" > "$tmp" && "$SB" check -c "$tmp" \
    && { [ "$ENGINE" != xray ] || "$XRAY" run -test -c "$xtmp" > /dev/null; } && echo "config OK"
  rc=$?; rm -rf "$tdir"; exit $rc
fi

[ "$(id -u)" -eq 0 ] || { echo "run it with sudo (or use the vpnon command)"; exit 1; }
parse_args "$@" || exit 2
xray_ok || exit 1
if netstat -rn -f inet | grep -Eq '^(0/1|1|128\.0/1) '; then
  echo "another VPN (Happ or OpenVPN) is on - turn it off first, then run vpnon again"
  exit 1
fi

HOME_DIR=$(eval echo "~${SUDO_USER:-$USER}")
STATE="$HOME_DIR/.hashi-vpn"; CFG="$STATE/config.json"; XCFG="$STATE/xray.json"
XNEW="$STATE/xray.new.json"   # not xray.json.new: Xray refuses a file not ending in .json
mkdir -p "$STATE" && chmod 700 "$STATE"
umask 077   # the config holds this device's credential
SUB=$(printf 'url = "%s"\n' "$SUB_URL" | curl -qfsS -m 15 -K - 2>/dev/null)
rc=1
[ -n "$SUB" ] && { build_config "$SUB" "$XNEW" > "$CFG.new"; rc=$?; }
[ "$rc" -eq 2 ] && { rm -f "$CFG.new" "$XNEW"; exit 2; }   # the asked-for route does not exist
if [ "$rc" -eq 0 ] && "$SB" check -c "$CFG.new" \
   && { [ "$ENGINE" != xray ] || "$XRAY" run -test -c "$XNEW" > /dev/null; }; then
  mv "$CFG.new" "$CFG"; [ "$ENGINE" = xray ] && mv "$XNEW" "$XCFG"
else
  rm -f "$CFG.new" "$XNEW"
  [ -s "$CFG" ] || { echo "could not fetch the subscription and no saved config exists"; exit 1; }
  # A saved pair is only usable by the engine that wrote it: a socks hop with no Xray behind it
  # carries nothing, a VLESS config needs none.
  if [ "$ENGINE" = xray ] && ! grep -q '"type":"socks"' "$CFG"; then echo "the saved config is not for Xray - run with --sing-box"; exit 1; fi
  if [ "$ENGINE" != xray ] && grep -q '"type":"socks"' "$CFG"; then echo "the saved config is for Xray - run without --sing-box"; exit 1; fi
  echo "could not refresh the config - using the last saved one"
fi
echo "connecting..."
[ "$ENGINE" = xray ] || exec "$SB" run -c "$CFG"

# Two processes; when either ends, the other is stopped, so vpnoff (or a crash of one) never
# leaves half a tunnel — a TUN with no Xray behind it would swallow all traffic.
pkill -f '[.]hashi-vpn/xray[.]json' 2>/dev/null
"$XRAY" run -c "$XCFG" & XP=$!
sleep 1
kill -0 "$XP" 2>/dev/null || { echo "Xray did not start"; exit 1; }
"$SB" run -c "$CFG" & SP=$!
trap 'kill "$XP" "$SP" 2>/dev/null' EXIT INT TERM
while kill -0 "$XP" 2>/dev/null && kill -0 "$SP" 2>/dev/null; do sleep 2; done
kill -0 "$XP" 2>/dev/null || echo "Xray stopped - VPN off"
RUNNER
}

filled_runner() {
  runner | while IFS= read -r line || [ -n "$line" ]; do
    line=${line//__SUBSCRIPTION__/"$SUBSCRIPTION"}
    line=${line//__DIRECT_SUFFIXES__/"$DIRECT_SUFFIXES"}
    printf '%s\n' "$line"
  done
}

if [ -n "$PRINT_RUNNER" ]; then filled_runner; exit 0; fi

# ---------------------------------------------------------------- install
[ "$(uname)" = Darwin ] || die "installing is for macOS; on another system use --bundle or --print-runner"
[ -x "$SING_BOX" ] || die "Happ is not installed (no sing-box at $SING_BOX). Install Happ from the App Store, then run this again."

( umask 077; filled_runner > "$HOME/hashi-vpn.sh" )
chmod 700 "$HOME/hashi-vpn.sh"

# The commands live between markers, so a re-run replaces them instead of appending.
ZRC="$HOME/.zshrc"; touch "$ZRC"
tmp=$(mktemp)
awk '/^# >>> hashi-vpn >>>$/{skip=1} !skip{print} /^# <<< hashi-vpn <<<$/{skip=0}' "$ZRC" > "$tmp" && cat "$tmp" > "$ZRC" && rm -f "$tmp"
cat >> "$ZRC" <<'ZSH'
# >>> hashi-vpn >>>
unalias vpnon vpnoff vpnwhich vpnuse 2>/dev/null
vpnon()    { sudo -b bash ~/hashi-vpn.sh "$@" > /dev/null 2>&1; sleep 4; vpnwhich; }
vpnoff()   { sudo pkill -f '[.]hashi-vpn/(config|xray)[.]json' && echo "hashi VPN off" || echo "hashi VPN was not running"; }
_vpnnow()  { curl -s -m 2 "http://127.0.0.1:19090/proxies/$1" | grep -o '"now": *"[^"]*"' | sed 's/.*"\([^"]*\)"$/\1/'; }
vpnwhich() { local p; p=$(_vpnnow pick); [ -n "$p" ] || { echo "hashi VPN is off"; return 1; }; if [ "$p" = auto ]; then echo "via $(_vpnnow auto) (auto)"; else echo "via $p (pinned)"; fi; }
# vpnuse            list the routes;  vpnuse 8443 / vpnuse auto   switch while connected
vpnuse()   { local all t m="" n=0; all=$(curl -s -m 2 http://127.0.0.1:19090/proxies/pick | grep -o '"all": *\[[^]]*\]' | grep -o '"[^"]*"' | tr -d '"' | grep -vx all)
             [ -n "$all" ] || { echo "hashi VPN is off"; return 1; }
             [ -n "$1" ] || { echo "routes:"; printf '  %s\n' ${(f)all}; vpnwhich; return; }
             for t in ${(f)all}; do [ "$t" = "$1" ] && { m=$t; n=1; break; }; case "$t" in *"$1"*) m=$t; n=$((n+1));; esac; done
             [ "$n" -eq 1 ] || { echo "no single route matches '$1':"; printf '  %s\n' ${(f)all}; return 1; }
             curl -s -m 2 -X PUT -H 'Content-Type: application/json' -d "{\"name\":\"$m\"}" http://127.0.0.1:19090/proxies/pick && vpnwhich; }
# <<< hashi-vpn <<<
ZSH

echo "installed ~/hashi-vpn.sh and the vpnon / vpnoff / vpnwhich / vpnuse commands"
echo "For route selection and checks, run: bash ~/hashi-vpn.sh --help"
if bash "$HOME/hashi-vpn.sh" --check; then
  echo
  echo "Done. If hashi VPN is running, type vpnoff first. Then open a NEW Terminal window,"
  echo "disconnect Happ, and type: vpnon"
else
  echo
  echo "Installed, but the check above failed — send this window's text to whoever sent you this file."
  exit 1
fi
