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

import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control.app.errors import Conflict
from control.app.models import NodeTransport, ProbeCredential
from control.app.services import keymaterial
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


def edge_credential(row: ProbeCredential) -> EdgeCredential:
    """The credential as the value object ``edge`` renders a client from.

    Contains decrypted material: it goes to a renderer and then to the prober, and never
    to a log record or an error message.
    """
    return EdgeCredential(subject=row.subject, secrets=json.loads(row.secrets))
