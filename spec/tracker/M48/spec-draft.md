# M48 — spec draft
Ref: a5a889d

The draft gate is automatic. The [five scenarios](../../c4/panel-mtls.c4) add MT-1 through MT-9. No application endpoint or dependency is planned. The draft check passed with nine rules awaiting coverage and 94 warnings about contract operations and existing container metadata.

- MT-1 and MT-2 keep management and SSH access while adding an optional public hostname. Invalid activation must leave working access in place.
- MT-3 through MT-6 require a valid active device at the public panel handshake, password login afterwards, no certificate request on subscription delivery, host isolation and no access logs.
- MT-7 and MT-8 cover the host-only signing key, per-device protected exports and confirmed selective revocation without a restart.
- MT-9 compares direct Caddy with M45 shared access on the disposable stand. The Mac and iPhone field walk remains separate and requires the owner.

[ADR 0005](../../decisions/0005-panel-device-trust.md) chooses the dedicated issuer and an allowlist of active devices. Verify this with the pinned Caddy image. No unresolved design questions.
