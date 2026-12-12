#!/usr/bin/env bash
# WHAT: replaces the sing-box binary that a Linux client's systemd service runs (by default
#       the service `hashi-vpn`) with the pinned release below, and restarts the service.
# WHY:  on 2026-12-12 every node moved from Xray 1.8.24 to 26.11.9. Clients built on
#       sing-box 1.12 stopped completing the Reality handshake against the new servers;
#       sing-box 1.14.9 completes it (measured against a live node's config). A client set
#       up earlier keeps working only once its binary is newer, and its config is left as
#       it is: the config holds the person's credential and is not this script's to rewrite.
#       The new binary must accept the existing config BEFORE anything is replaced, so a
#       config in a format 1.14 no longer reads leaves the working setup untouched.
# HOW:  sudo bash scripts/client-update-sing-box-linux.sh [SERVICE]
#       Reads the binary and config path from the service's ExecStart, verifies the
#       download against the digest pinned here, runs `sing-box check` on the config with
#       the new binary, and only then swaps it in (old one kept as <binary>.old).
#       Exit 1 with a sentence on any failure; nothing is changed unless the check passes.

set -euo pipefail

SERVICE="${1:-hashi-vpn}"

# Pinned to an exact version with its release digests, never "latest": a client binary
# that changes under a person changes how their traffic looks on the wire.
SING_BOX_VERSION="1.14.9"
SHA256_LINUX_AMD64="24cadd90f6907ea0c5786a7dd61a3bfc1aa6b6fd0c4455fcf8737b57f6018f33"
SHA256_LINUX_ARM64="4b5430e10694163a03abe0781213a4e1d9120394c21b65edcd6337d1b3a0d505"

die() { echo "client-update-sing-box-linux: $1" >&2; exit 1; }

[ "$(uname -s)" = Linux ] || die "this is for Linux; on a Mac use scripts/client-setup-macos.sh"
[ "$(id -u)" -eq 0 ] || die "run it with sudo: it replaces a system binary and restarts $SERVICE"
systemctl cat "$SERVICE" >/dev/null 2>&1 || die "there is no systemd service called $SERVICE"

case "$(uname -m)" in
  x86_64)  ARCH=linux-amd64; EXPECTED="$SHA256_LINUX_AMD64" ;;
  aarch64) ARCH=linux-arm64; EXPECTED="$SHA256_LINUX_ARM64" ;;
  *) die "unsupported CPU $(uname -m)" ;;
esac

# `systemctl show` prints ExecStart as "{ path=... ; argv[]=BIN ARGS ; ... }".
EXEC=$(systemctl show -p ExecStart --value "$SERVICE" | sed -n 's/.*argv\[\]=\([^;]*\);.*/\1/p')
[ -n "$EXEC" ] || die "could not read ExecStart of $SERVICE"
BIN=$(printf '%s\n' "$EXEC" | awk '{print $1}')
CFG=$(printf '%s\n' "$EXEC" | awk '{for (i = 1; i < NF; i++) if ($i == "-c" || $i == "--config") print $(i + 1)}')
[ -x "$BIN" ] || die "$SERVICE runs $BIN, which is not an executable file"
[ -n "$CFG" ] && [ -r "$CFG" ] || die "could not find the config $SERVICE passes with -c (ExecStart: $EXEC)"
echo "service $SERVICE: $BIN ($("$BIN" version 2>/dev/null | head -1)), config $CFG"

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
NAME="sing-box-$SING_BOX_VERSION-$ARCH"
curl -fsSL --retry 3 -o "$WORK/sb.tgz" \
  "https://github.com/SagerNet/sing-box/releases/download/v$SING_BOX_VERSION/$NAME.tar.gz" \
  || die "could not download sing-box $SING_BOX_VERSION"
DIGEST=$(sha256sum "$WORK/sb.tgz" | cut -d' ' -f1)
[ "$DIGEST" = "$EXPECTED" ] || die "checksum mismatch for $NAME: got $DIGEST - refusing to install"
tar -xzf "$WORK/sb.tgz" -C "$WORK"
NEW="$WORK/$NAME/sing-box"

"$NEW" check -c "$CFG" \
  || die "sing-box $SING_BOX_VERSION rejects $CFG (an older config format) - nothing was changed"

systemctl stop "$SERVICE"
cp -p "$BIN" "$BIN.old"
install -m 755 "$NEW" "$BIN"
systemctl start "$SERVICE"
sleep 3
if systemctl is-active --quiet "$SERVICE"; then
  echo "$SERVICE is running sing-box $SING_BOX_VERSION (previous binary kept at $BIN.old)"
else
  journalctl -u "$SERVICE" -n 20 --no-pager || true
  die "$SERVICE did not start with the new binary; restore with: sudo install -m 755 $BIN.old $BIN && sudo systemctl start $SERVICE"
fi
