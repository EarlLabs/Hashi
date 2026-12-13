# M42 — production host found; SSH access blocked

2026-12-06. Follow-up to [the merge record](merge.md), after the owner pointed
out that the production server is documented in this repository.

The earlier statement that no production target was recorded was incorrect.
The [field checklist](../field-checklist.md) identifies the entry address, and
the [M11 field inventory](../M11/field-inventory.md) records the entry's operator
account. The local SSH configuration has a matching host/account entry. Later
architecture records describe the control plane and entry sharing the Russian
host. These are historical records; the current installation still needs a
live inspection.

Read-only checks on 2026-12-06:

- Direct SSH to the recorded entry address timed out before authentication.
- SSH to the recorded leaf succeeded; its running containers are the Xray and
  two AmneziaWG data-plane services. No control-plane container was listed.
- SSH to the entry through that leaf also timed out. Separate TCP probes from
  the leaf timed out on the entry's SSH, HTTP and HTTPS ports.

No production files, services, database or node configuration were changed.
These observations establish an access failure, not its cause: the address may
have changed or the route may be unavailable. The owner was asked for the SSH
command or alias currently used for the production panel server.

The merged release remains ready for deployment. Once access is available,
inspect the installation and compose overlays, back up and rehearse pending
migrations against a production copy, deploy while preserving publication and
bot egress, and verify service health and the schema revision. A real
Telegram/phone walk is still separate from the automated stand acceptance.
