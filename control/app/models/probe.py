"""The health watch's own credential on a transport — M43.1.

WHAT: ``ProbeCredential`` — one identity per node transport, minted for the control plane
      and never for a person; the inside-level check connects with it.
WHY:  the watch has to be a real client of each protocol, and a client needs a credential
      the node authorises. It must appear in no user's subscription, no user count and no
      link limit (HW-11 to HW-13). Every one of those is computed from ``users``,
      ``subscriptions`` and ``credentials``, so the probe's identity lives in none of the
      three: a row in ``credentials`` would need a user and a link to hang from, and an
      invented "probe user" is a user that every count and every revocation fan-out then
      has to remember to exclude. A table of its own cannot be reached by a query that
      forgot to.
HOW:  the same two columns ``Credential`` has (``subject`` and the encrypted client
      ``secrets``) and one more: ``placed_at``, set by whatever pushes the credential to the
      node and NULL until then. The inside check refuses to run on a row that has not been
      placed, because a client presenting a credential the node was never given fails
      exactly like a dead tunnel, which would be a false failure of a node that is fine
      (HW-27). One row per node transport, enforced by the database.
"""

import datetime

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from control.app.models.base import Base, EncryptedText, TimestampMixin, new_id


class ProbeCredential(Base, TimestampMixin):
    """The watch's identity on one node × transport."""

    __tablename__ = "probe_credentials"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)

    # Unique: a node transport has exactly one probe identity, so "which credential does
    # the watch present here" has one answer.
    node_transport_id: Mapped[str] = mapped_column(
        ForeignKey("node_transports.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )

    # The transport's opaque identity, as ``Credential.subject``. Possessing it is access.
    subject: Mapped[str] = mapped_column(EncryptedText(512), nullable=False)

    # Any further client-scoped material, one JSON object in one encrypted string.
    secrets: Mapped[str] = mapped_column(EncryptedText(4096), nullable=False, default="{}")

    # When a push last put this credential on the node. NULL: never placed.
    placed_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
