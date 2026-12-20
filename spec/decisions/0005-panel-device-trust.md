# Require the dedicated issuer and an active device identity

M7 keeps password login behind a private listener. M48 adds an optional public hostname whose TLS policy must distinguish two devices signed by the same CA.

Use stock Caddy 2.8.4 with issuer validation and an allowlist of active leaf certificates. Issuer trust alone would continue to admit a lost phone. Updating the allowlist avoids distributing a revocation list or adding a service. The issuer tools retain the signing key on the panel host. Caddy needs only public verification material.

Validate and reload the policy through the existing local administration interface. With zero active devices the panel must deny every public handshake. The implementation gate must prove both issuer and leaf checks with the pinned binary, including after reload. Preserve M7 private IP access and isolate public HTTP authority from TLS policies on the shared port.

While public panel access is enabled, Caddy disables TLS session tickets across the instance. Each new connection checks the current device policy where required. Established connections can finish. Subscription clients still connect without a device certificate and receive the same content, with the CPU and latency cost of a full handshake on new connections. Private-only mode retains its existing TLS policy.
