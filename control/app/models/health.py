"""What the health watch remembers about each node, and the alerts it owes — M43.2.

WHAT: ``NodeHealth`` (one row per watched node: up, down or not yet known, the run of
      passes and failures that decide it, when it was last checked and changed, and the
      hop reading the next pass compares against), ``NodeHealthResult`` (the last pass's
      results for that node, one row per check) and ``HealthAlert`` (one row per change
      of state that has to be announced).
WHY:  a node's state may change only past a configured run of failures or successes
      (HW-15, HW-16), and that run has to survive a restart, or a control plane that
      restarts mid-outage would announce the same outage twice (HW-17). The results retain the
      current failures (HW-28). A down alert retains a triggering check across later
      passes with no failing result.
HOW:  every column is a number, a timestamp or a member of a closed vocabulary. There is
      no free-text and no JSON column on purpose: this is the table a record of who
      connected to what would grow in if a column let it (HW-22). ``status``, ``kind``
      and the result columns are stored as the text of the enums in
      ``services/health_checks`` and ``HealthStatus`` / ``AlertKind`` below; the model
      imports nothing from ``services``, so the result columns are plain strings. A row
      here names a node by its id and nothing else.

      ``HealthAlert`` rows are never updated by the watch after they are inserted. What
      delivers them sets ``delivered_at`` and counts attempts.
"""

import datetime
import enum

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from control.app.models.base import Base, EnumText, new_id


class HealthStatus(enum.StrEnum):
    # Never checked, or not checked since it came back into the watched states. Leaving
    # this state upward is silent; leaving it downward is announced (HW-18).
    UNKNOWN = "unknown"
    UP = "up"
    DOWN = "down"


class AlertKind(enum.StrEnum):
    DOWN = "down"
    UP = "up"


class NodeHealth(Base):
    """The watch's persisted view of one node."""

    __tablename__ = "node_health"

    node_id: Mapped[str] = mapped_column(
        ForeignKey("nodes.id", ondelete="CASCADE"), primary_key=True
    )
    status: Mapped[HealthStatus] = mapped_column(
        EnumText(HealthStatus, 16), nullable=False, default=HealthStatus.UNKNOWN
    )
    # Consecutive passes that had a failing check, and consecutive passes that had none
    # and at least one passing check. A pass that could only say "could not ask" moves
    # neither. One of the two is always 0 after a pass that moved either.
    failing_streak: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    passing_streak: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    checked_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    # When ``status`` last took its present value.
    changed_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    # The entry's hop interface as the last pass read it: the aggregate three numbers and
    # nothing about a peer. NULL when no pass has read one.
    hop_latest_handshake: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    hop_received_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    hop_sent_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class NodeHealthResult(Base):
    """One check's result from the node's last pass."""

    __tablename__ = "node_health_results"
    __table_args__ = (Index("ix_node_health_results_node_id", "node_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    node_id: Mapped[str] = mapped_column(
        ForeignKey("node_health.node_id", ondelete="CASCADE"), nullable=False
    )
    check: Mapped[str] = mapped_column(String(32), nullable=False)
    level: Mapped[str] = mapped_column(String(16), nullable=False)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(String(64), nullable=False)
    # The row's own config name, a label the operator chose for a node's configuration;
    # NULL for a check about the node itself.
    transport: Mapped[str | None] = mapped_column(String(64), nullable=True)


class HealthAlert(Base):
    """One change of state that has to reach the owner."""

    __tablename__ = "health_alerts"
    __table_args__ = (Index("ix_health_alerts_node_id", "node_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    node_id: Mapped[str] = mapped_column(
        ForeignKey("nodes.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[AlertKind] = mapped_column(EnumText(AlertKind, 16), nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # NULL while nothing has announced it.
    delivered_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    failed_check: Mapped[str | None] = mapped_column(String(32), nullable=True)
    failed_level: Mapped[str | None] = mapped_column(String(16), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_attempt_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
