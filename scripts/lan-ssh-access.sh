#!/usr/bin/env bash
# WHAT: lets the owner's Mac SSH into this Linux machine over the local network: makes
#       sure an SSH server runs, allows it through ufw for private LAN ranges only, and
#       adds the Mac's public key to the invoking user's authorized_keys.
# WHY:  the owner's desktop sits on the same LAN as the Mac but had no SSH server, so
#       fixing its VPN client meant relaying commands by hand (2026-12-12). A PUBLIC key
#       is safe in a public repository; it grants nothing without the private half, which
#       never leaves the Mac. Password logins are left as they are.
# HOW:  sudo bash scripts/lan-ssh-access.sh          set it up, print user and addresses
#       sudo bash scripts/lan-ssh-access.sh --undo   remove the key again
set -euo pipefail
KEY="ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAILj8CLVKMADrJn4CvqzD7dEInb3WjVZr7CgzGQbTUusF owner-mac"
die() { echo "lan-ssh-access: $1" >&2; exit 1; }
[ "$(id -u)" -eq 0 ] || die "run it with sudo"
U="${SUDO_USER:-root}"; H=$(getent passwd "$U" | cut -d: -f6); AK="$H/.ssh/authorized_keys"
if [ "${1:-}" = "--undo" ]; then
  [ -f "$AK" ] && sed -i '/ owner-mac$/d' "$AK"; echo "key removed for $U"; exit 0
fi
if ! command -v sshd >/dev/null 2>&1 && [ ! -x /usr/sbin/sshd ]; then
  if command -v apt-get >/dev/null; then apt-get update -qq && apt-get install -y -qq openssh-server
  elif command -v dnf >/dev/null; then dnf install -y -q openssh-server
  elif command -v pacman >/dev/null; then pacman -S --noconfirm openssh
  else die "no SSH server and no known package manager - install openssh-server by hand"; fi
fi
systemctl enable --now ssh 2>/dev/null || systemctl enable --now sshd || die "could not start the SSH server"
if command -v ufw >/dev/null && ufw status | grep -q "Status: active"; then
  for net in 192.168.0.0/16 10.0.0.0/8 172.16.0.0/12; do ufw allow from "$net" to any port 22 proto tcp >/dev/null; done
fi
install -d -m 700 -o "$U" -g "$(id -gn "$U")" "$H/.ssh"
touch "$AK"; grep -qF "$KEY" "$AK" || echo "$KEY" >> "$AK"
chown "$U":"$(id -gn "$U")" "$AK"; chmod 600 "$AK"
echo "SSH ready for user: $U"
echo "addresses: $(hostname -I 2>/dev/null)"
