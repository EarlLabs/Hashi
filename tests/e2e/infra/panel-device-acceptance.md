# Disposable panel-device acceptance

Use a disposable Linux Docker engine with Compose v2, OpenSSL and the checkout's
Python environment. Preload the same revision's CI images (hashi-e2e-control
and hashi-e2e-caddy) and postgres:16.4-alpine. Docker pulls the pinned Xray
image on a cache miss. Preload ghcr.io/xtls/xray-core:26.11.9 for offline replay.
The regular e2e suite collects this scenario. For a separate acceptance run, start
with images only. The scenario allocates its own project, network and database.

On a native Linux runner the stand keeps generated files under /tmp.
If the runner and daemon have separate /tmp directories and share the checkout,
export M48_DAEMON_CHECKOUT with the engine's absolute path to the same checkout.
The public policy directory must be shared under that path to exercise the
deployment's read-only bind mount. The private issuer uses the runner's /tmp.

From the checkout run

```sh
.venv/bin/python -m pytest -q tests/e2e/infra/test_panel_devices_on_the_stand.py
```

Record the exit status and pytest pass count. Each replay creates a new user and
identities. The check compares the original subscription across activation and
revocation, checks TLS alerts against the application request count, and reads
back the limit changed through the authenticated panel API.

The owner field check requires importing separate identities on the physical Mac
and iPhone, opening the panel on mobile data, logging in and changing a user's
link limit. Check a device without the identity, revoke the phone from the Mac,
then reconnect from both and refresh the original subscription. Follow the
[device guide](../../../docs/deploy/device-certificates.md).
