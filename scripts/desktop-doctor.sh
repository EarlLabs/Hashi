#!/usr/bin/env bash
# WHAT: one run that gets the owner's Linux desktop to a state Claude can work on over the
#       LAN: reports disk health, repairs a half-finished dpkg/apt state where it can,
#       makes sure an SSH server runs (with scripts/lan-ssh-access.sh adding the Mac's key),
#       and records the VPN service's state. Prints a short summary at the end; the full
#       report stays on the machine at /tmp/hashi-desktop-report.txt.
# WHY:  on 2026-12-12 the desktop's VPN stopped connecting after the nodes moved to Xray
#       26.11.9, the owner could only run a script there (no pasting), apt was broken
#       ("dpkg returned an error code (1)") and the disk is failing - so the SSH server the
#       fix needed would not install. Relaying one command at a time by hand did not work.
#       Nothing here removes a package: when dpkg cannot configure one, the report names
#       it and the SSH server is installed around it (`apt-get download` + `dpkg -i`).
#       The report masks UUIDs and keys, and the summary carries no credential.
# HOW:  sudo bash scripts/desktop-doctor.sh          (from the repository's root)

set -u
REPORT=/tmp/hashi-desktop-report.txt
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ "$(id -u)" -eq 0 ] || { echo "run it with sudo"; exit 1; }
: > "$REPORT"; chmod 644 "$REPORT"
log()  { printf '%s\n' "$*" | tee -a "$REPORT"; }
sect() { log ""; log "===== $*"; }
mask() { sed -E 's/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/<uuid>/g; s/("(private_key|public_key|password|short_id)"[^"]*")[^"]*/\1<x>/g'; }
export DEBIAN_FRONTEND=noninteractive
# Short network timeouts: without a VPN some repositories never answer, and the default
# waits make a stuck download look like a hung machine.
APT_OPTS=(-o Acquire::http::Timeout=10 -o Acquire::https::Timeout=10 -o Acquire::Retries=0 -o DPkg::Lock::Timeout=60)

sect "system"
USER_NAME="${SUDO_USER:-root}"
IPS=$(hostname -I 2>/dev/null)
log "user: $USER_NAME   addresses: $IPS"
df -h / | tee -a "$REPORT"
DISK_ERRS=$(dmesg 2>/dev/null | grep -i -c -E 'i/o error|ata[0-9.]*: .*error|nvme.*error|remount.*read-only|EXT4-fs error')
log "disk error lines in dmesg: $DISK_ERRS"
dmesg 2>/dev/null | grep -i -E 'i/o error|ata[0-9.]*: .*error|nvme.*error|remount.*read-only|EXT4-fs error' | tail -5 >> "$REPORT"

sect "dpkg / apt repair"
log "dpkg --configure -a (output shown live, up to 5 min)..."
timeout 300 dpkg --configure -a 2>&1 | tee /tmp/hd-dpkg.txt | tail -n +1; DPKG_RC=${PIPESTATUS[0]}
tail -15 /tmp/hd-dpkg.txt >> "$REPORT"
BROKEN=$(grep -o 'error processing package [^ ]*' /tmp/hd-dpkg.txt | awk '{print $4}' | sort -u | tr '\n' ' ')
log "dpkg --configure -a rc=$DPKG_RC  failing packages: ${BROKEN:-none}"
# Why each package fails, in one line each: the reason sits a few lines above dpkg's
# "error processing package" line, and the usual ones for kernel packages are a full
# /boot and a DKMS module that does not build against the new kernel.
BOOT_USE=$(df --output=pcent /boot 2>/dev/null | tail -1 | tr -d ' %')
log "/boot used: ${BOOT_USE:-?}%   / used: $(df --output=pcent / | tail -1 | tr -d ' ')"
command -v dkms >/dev/null && { log "dkms status:"; dkms status 2>&1 | tee -a "$REPORT"; }
REASON=$(grep -i -E 'no space left|dkms|bad return status|exited with return code|input/output|read-only|error:|failed' /tmp/hd-dpkg.txt | grep -v 'error processing package' | sort | uniq -c | sort -rn | head -4 | sed 's/^ *//' | tr '\n' ';')
log "reason lines: ${REASON:-none found}"
log "openssh-server on its own:"
timeout 120 dpkg --configure openssh-server 2>&1 | tail -6 | tee -a "$REPORT"
if command -v apt-get >/dev/null; then
  log "apt-get -f install (up to 5 min)..."
  timeout 300 apt-get "${APT_OPTS[@]}" -f install -y 2>&1 | tee /tmp/hd-apt.txt; APT_RC=${PIPESTATUS[0]}
  tail -15 /tmp/hd-apt.txt >> "$REPORT"
  log "apt-get -f install rc=$APT_RC"
fi

sect "ssh server"
have_sshd() { command -v sshd >/dev/null 2>&1 || [ -x /usr/sbin/sshd ]; }
if ! have_sshd && command -v apt-get >/dev/null; then
  log "installing openssh-server (up to 5 min)..."
  timeout 300 apt-get "${APT_OPTS[@]}" install -y openssh-server 2>&1 | tee -a "$REPORT"; [ "${PIPESTATUS[0]}" -eq 0 ] || {
    log "apt could not install openssh-server - installing it around the broken package"
    D=$(mktemp -d); ( cd "$D" && timeout 300 apt-get "${APT_OPTS[@]}" download openssh-server openssh-sftp-server openssh-client >> "$REPORT" 2>&1 )
    ls "$D"/*.deb >/dev/null 2>&1 && timeout 300 dpkg -i "$D"/*.deb 2>&1 | tee -a "$REPORT"
    rm -rf "$D"
  }
fi
if have_sshd; then
  bash "$HERE/lan-ssh-access.sh" 2>&1 | tee -a "$REPORT"
else
  log "SSH server still not installed"
fi
SSH_STATE=$( (systemctl is-active ssh 2>/dev/null; systemctl is-active sshd 2>/dev/null) | grep -m1 -x active || echo inactive)
log "ssh: $SSH_STATE"

sect "vpn service"
VPN_STATE=$(systemctl is-active hashi-vpn 2>/dev/null || true)
log "hashi-vpn: ${VPN_STATE:-missing}"
EXEC=$(systemctl show -p ExecStart --value hashi-vpn 2>/dev/null | sed -n 's/.*argv\[\]=\([^;]*\);.*/\1/p')
log "ExecStart: $EXEC"
BIN=$(printf '%s\n' "$EXEC" | awk '{print $1}')
[ -x "$BIN" ] && log "binary version: $("$BIN" version 2>/dev/null | head -1)"
CFG=$(printf '%s\n' "$EXEC" | awk '{for (i = 1; i < NF; i++) if ($i == "-c") print $(i + 1)}')
if [ -n "$CFG" ] && [ -r "$CFG" ] && command -v python3 >/dev/null; then
  python3 - "$CFG" <<'EOF' | tee -a "$REPORT"
import json, sys
c = json.load(open(sys.argv[1]))
for o in c.get("outbounds", []):
    print("outbound:", o.get("tag"), o.get("type"), o.get("server"), o.get("server_port"), o.get("outbounds") or "")
print("final:", c.get("route", {}).get("final"))
EOF
fi
journalctl -u hashi-vpn -n 30 --no-pager 2>/dev/null | mask >> "$REPORT"

echo
echo "================ SUMMARY (send these three lines) ================"
echo "SSH: $SSH_STATE  user=$USER_NAME  ip=$IPS"
echo "disk-errors=$DISK_ERRS  broken-packages=${BROKEN:-none}  vpn=${VPN_STATE:-missing}"
echo "boot=${BOOT_USE:-?}%  reason: ${REASON:-none found}"
echo "full report: $REPORT"
