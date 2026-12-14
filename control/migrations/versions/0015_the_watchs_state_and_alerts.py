"""The health watch's per-node state, its last results and its alerts.

WHAT: ``node_health`` (one row per watched node), ``node_health_results`` (the last pass's
results for that node) and ``health_alerts`` (one row per change of state to announce).
WHY: a node's state changes only past configured thresholds and must survive a restart
(M43.2, HW-15 to HW-19, HW-22).
HOW: every column is a number, a timestamp or a short closed-vocabulary string; there is
no free-text column. All three cascade from the node.
"""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "node_health",
        sa.Column("node_id", sa.String(36), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("failing_streak", sa.Integer(), nullable=False),
        sa.Column("passing_streak", sa.Integer(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("hop_latest_handshake", sa.BigInteger(), nullable=True),
        sa.Column("hop_received_bytes", sa.BigInteger(), nullable=True),
        sa.Column("hop_sent_bytes", sa.BigInteger(), nullable=True),
        sa.ForeignKeyConstraint(["node_id"], ["nodes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("node_id"),
    )
    op.create_table(
        "node_health_results",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("node_id", sa.String(36), nullable=False),
        sa.Column("check", sa.String(32), nullable=False),
        sa.Column("level", sa.String(16), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(64), nullable=False),
        sa.Column("transport", sa.String(64), nullable=True),
        sa.ForeignKeyConstraint(["node_id"], ["node_health.node_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_node_health_results_node_id", "node_health_results", ["node_id"])
    op.create_table(
        "health_alerts",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("node_id", sa.String(36), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["node_id"], ["nodes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_health_alerts_node_id", "health_alerts", ["node_id"])


def downgrade() -> None:
    op.drop_table("health_alerts")
    op.drop_table("node_health_results")
    op.drop_table("node_health")
