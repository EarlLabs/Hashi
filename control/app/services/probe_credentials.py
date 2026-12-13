"""The watch's own credential on each transport — M43.1.

WHAT: minting, finding and rendering the one ``ProbeCredential`` per node transport.
WHY:  the inside-level check is a real client, and a client needs an identity. That
      identity is the control plane's own: it is never a user, so it is in no
      subscription, no user count and no link limit (HW-11 to HW-13).
HOW:  minted through ``keymaterial.mint`` at CLIENT scope, exactly as a user's credential
      is, so the transport's declaration alone decides what an identity on it is and this
      module recognises no protocol. Stored in ``probe_credentials`` (see the model for
      why a table of its own). Pushing it to the node, and setting ``placed_at``, is the
      apply path's job and is not done here.
"""

import itertools
import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control.app.errors import Conflict
from control.app.models import NodeTransport, ProbeCredential, TransportPurpose
from control.app.services import addresses, keymaterial
from edge.addressing import carriage_problem, pool
from edge.node import Credential as EdgeCredential
from edge.registry import KeyScope, discover


async def find(session: AsyncSession, node_transport_id: str) -> ProbeCredential | None:
    """The probe credential on one node transport, or ``None`` when none was minted."""
    result = await session.execute(
        select(ProbeCredential).where(ProbeCredential.node_transport_id == node_transport_id)
    )
    return result.scalar_one_or_none()


async def ensure(session: AsyncSession, node_transport: NodeTransport) -> ProbeCredential:
    """The probe credential on this transport, minted if it has none. Idempotent.

    Never re-mints an existing one: a credential already placed on a node would stop
    working, and a probe locked out of its own node reads as a dead tunnel.
    """
    existing = await find(session, node_transport.id)
    if existing is not None:
        return existing

    meta = discover().get(node_transport.transport_name)
    if meta is None:
        raise Conflict(
            f"transport {node_transport.transport_name!r} is not installed here, so the "
            "watch cannot be given an identity on it"
        )
    minted = keymaterial.mint(meta.key_material, KeyScope.CLIENT)
    # "subject" is the transport's declared name for a client's identity, taken out of the
    # minted material the way ``users`` does it, so this module never decides what one is.
    subject = minted.secrets.pop("subject", None) or minted.params.pop("subject", None)
    if subject is None:
        raise Conflict(
            f"transport {node_transport.transport_name!r} declares no client-scoped "
            "identity, so the watch cannot connect through it"
        )
    row = ProbeCredential(
        node_transport_id=node_transport.id,
        subject=subject,
        secrets=json.dumps({**minted.secrets, **minted.params}),
    )
    session.add(row)
    await session.flush()
    return row


def probe_address(node_transport: NodeTransport) -> str | None:
    """The tunnel address the watch holds on a transport that gives consumers one.

    THE ADDRESS JUST PAST THE POOL, and that is the decision. A user-facing wg-family row
    hands each person the lowest free address of a pool of ``pool_size`` (M17), and the
    link-limit and capacity arithmetic count pool slots against people. Taking a slot would
    make every one of those numbers one short, silently. The first address after the pool
    is outside all of them, derived from the row rather than stored, and moves with a
    resize. Rejected: a second pool, which is a new operator-facing setting for a thing
    nobody should have to size.

    ``None`` when the transport hands out no addresses (nothing to choose), and also when
    the address after the pool is not one the tunnel can carry (the pool fills its network):
    ``rendered_for`` then reports the row as unplaceable instead of refusing the apply.
    """
    spec = addresses.spec_for(node_transport.transport_name)
    if spec is None:
        return None
    first = str(node_transport.params[spec.name])
    size = node_transport.pool_size or 1
    after = next(itertools.islice(pool(first, size + 1), size, None), None)
    within = str(node_transport.params.get(spec.within, ""))
    if after is None or carriage_problem(after, within) is not None:
        return None
    return after


def rendered_for(row: ProbeCredential, node_transport: NodeTransport) -> EdgeCredential | None:
    """The probe credential as ``edge`` renders it into a server config, or ``None``.

    ``None`` means this row cannot take the watch: the transport wants an address for each
    consumer and none is free. It is then left out of the config and never marked placed.
    Contains decrypted material; it goes to a renderer and never to a log.
    """
    secrets = json.loads(row.secrets)
    spec = addresses.spec_for(node_transport.transport_name)
    if spec is not None:
        address = probe_address(node_transport)
        if address is None:
            return None
        secrets[spec.name] = address
    return EdgeCredential(subject=row.subject, secrets=secrets)


async def ensure_for_node(session: AsyncSession, node_id: str) -> None:
    """Mint the watch's credential on every enabled user-facing row of one node.

    Called by apply before it renders, so the render that is pushed already carries it.
    A transport this image does not ship is skipped, as ``users`` skips it.
    """
    installed = discover()
    listed = await session.execute(
        select(NodeTransport)
        .where(NodeTransport.node_id == node_id)
        .where(NodeTransport.enabled.is_(True))
        .where(NodeTransport.purpose == TransportPurpose.USERS)
    )
    for row in listed.scalars().unique():
        if row.transport_name in installed:
            await ensure(session, row)


async def discard(session: AsyncSession, node_transport_id: str) -> None:
    """Forget the watch's credential on one transport, so the next apply mints a new one.

    Used by key rotation: a node that may have been compromised may have leaked the
    watch's identity along with the users'.
    """
    row = await find(session, node_transport_id)
    if row is not None:
        await session.delete(row)
        await session.flush()
