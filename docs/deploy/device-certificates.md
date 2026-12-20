# Open the panel from your Mac and iPhone

Start with the existing panel running and working private access. Keep the management tunnel or SSH fallback available throughout. Choose a separate lowercase DNS hostname for the panel pointing to the existing public TLS entry. Keep the subscription hostname (`HASHI_PUBLIC_HOST`) and subscription URLs as they are. Only the new panel hostname asks for a device certificate. Safari still needs the panel password after TLS admits the device.

## Prepare and enable access

On the panel host, use the existing operator account, local Docker daemon and deployment checkout. In the shell, set these three variables to your own values before running the commands below.

| Variable | Value |
|---|---|
| HASHI_PANEL_HOST | New panel DNS name |
| HASHI_PANEL_ISSUER_DIR | Fresh absolute path for the private CA, device keys and registry |
| HASHI_PANEL_POLICY_DIR | Separate fresh absolute path for Caddy's public policy |

Choose local physical paths outside the checkout, without symlinks or parent traversal, below an operator-controlled directory. Keep issuer state outside backups, container mounts and build contexts. Only the public policy directory is mounted in Caddy. Its filesystem must support hard links and Caddy must be able to read owner-only files.

```sh
export HASHI_PANEL_HOST HASHI_PANEL_ISSUER_DIR HASHI_PANEL_POLICY_DIR
umask 077
mkdir -m 700 -- "${HASHI_PANEL_ISSUER_DIR:?}" "${HASHI_PANEL_POLICY_DIR:?}"
devices() {
    python3 deploy/caddy/panel_devices.py --state "$HASHI_PANEL_ISSUER_DIR" \
        --policy "$HASHI_PANEL_POLICY_DIR" --hostname "${HASHI_PANEL_HOST:?}" "$@"
}
devices prepare
```

Continue only after preparation succeeds. It checks the running base Caddy and saves an empty allowlist. Select **one** command matching your current publication mode. Keep the same deployment environment and project.

| Current access | Enable now and on every subsequent start |
|---|---|
| Management tunnel | `make up-panel PANEL_MTLS=1` |
| SSH forwarding | `make up-panel-over-ssh PANEL_MTLS=1` |

On shared 443 (M45), leave Xray on the public socket and retain the existing loopback `HASHI_PUBLIC_TLS_PUBLISH` mapping. Xray hands ordinary TLS to Caddy there. The overlay needs no extra port. While enabled, Caddy disables TLS session tickets across hostnames. New subscription connections also pay the CPU and latency cost of full handshakes.

## Issue and install one identity per device

```sh
devices status
devices issue mac
devices issue phone
devices list
```

Check each command succeeds. Enter a separate strong export password at each prompt. Each identity.p12 contains a private key that lets its holder authenticate as that one device until revoked. The signing key stays on the panel host.

On the Mac, use an authenticated SSH connection with a verified host key. Set PANEL_SSH to your existing SSH alias and ISSUER_PATH to the absolute issuer directory on the remote host. In a private, unsynced local directory:

```sh
umask 077
scp "$PANEL_SSH:$ISSUER_PATH/device-mac/identity.p12" ./mac.p12
```

On iPhone, use an owner-controlled SSH/SFTP client with the verified host key, directly or over the management tunnel. Download only device-phone/identity.p12 from the issuer directory into local On My iPhone storage. Keep passwords separate from the transfers. Avoid mail, shared folders, cloud storage and synced downloads. Never copy the issuer directory or CA key.

- **Mac.** Open Keychain Access, select the login keychain, choose File → Import Items, select mac.p12 and enter its export password. Under My Certificates check the imported identity expands to show its private key. Leave trust settings at their defaults. [Apple’s Keychain Access guide](https://support.apple.com/guide/keychain-access/import-and-export-keychain-items-kyca35961/mac)
- **iPhone.** Open the local .p12 with the system profile installer. If prompted to select a device, select the iPhone. Open Settings → Profile Downloaded (or General → VPN & Device Management), inspect the pending identity, tap Install, then supply the device passcode and export password when requested. Menu names and the file handoff depend on iOS and the transfer app. If no profile appears, check the download is local and reopen it promptly. Keep normal device protections and default trust settings. [Apple’s profile installation instructions](https://support.apple.com/en-us/102400) · [Certificate payload guidance](https://support.apple.com/guide/deployment/dep91d2eb26/web) · [iPhone profile settings](https://support.apple.com/guide/iphone/iph6c493b19/ios)

In Safari open the HTTPS panel hostname. If Safari offers an identity chooser, select this device’s issued identity. Sign in with the normal panel password. After confirming access, remove the downloaded transfer copy from local storage and deleted items. Keep the installed identity.

## Lost phone, recovery and rollback

From the Mac, connect privately to the panel host. Use the same checkout, variables and devices function.

```sh
devices list
devices revoke phone
devices status
devices list
```

Confirm success and the remaining membership. New phone handshakes should fail immediately. An established connection can finish, so test with a fresh connection. The Mac remains authorized. Use a fresh name for a replacement phone.

- **No login page on an authorized device.** Check DNS, hostname, server certificate validity, installed private key, selected identity, registry membership and live status. If the password page opens, TLS has succeeded. Use the normal panel credentials.
- **Update interrupted.** Check the reported disk, permissions, mount or admin error. With Caddy online run `devices recover`, then status and list. If no journal exists, check membership before retrying. Keep any inactive export on the host and issue under a new name. Investigate unexpected drift before changing files.
- **Caddy down after activation or during recovery.** Run the same opt-in Make command above with the original project and paths. It reconciles pending membership before startup and confirms live policy. Retry that command if interrupted.
- **Initial prepare interrupted.** Keep base Caddy running, quarantine the unused directories privately and prepare with fresh ones. For failed activation or rollback, run the original publication target with `PANEL_MTLS=0`. Use the [private access and SSH fallback](runbook.md#reaching-the-panel). Confirm private login, public panel closure and normal subscription delivery. Leave subscription DNS, links and the shared listener in place.

## Owner field check (pending on real devices)

The installation steps are guidance. Disposable stand checks cover the TLS policy directly and through Xray. Actual Safari prompts and this field walk need verification on the owner’s devices.

1. From an ordinary network, open the panel on the enrolled Mac, log in and change a setting.
2. On the enrolled iPhone using mobile data with the tunnel and SSH disconnected, log in and change a user’s link limit.
3. On a friend’s unenrolled phone, open the same panel address. Expect a connection error before any page or application request. Keep access logging off.
4. Revoke the iPhone from the Mac. On a fresh connection confirm the iPhone fails and the Mac still opens the panel.
5. Check the friend’s existing subscription refreshes without a certificate before, during and after revocation. Check the same behavior on direct Caddy and after the shared-443 handoff. Record outcomes without hostnames, subscription URLs, credentials or identity files.
