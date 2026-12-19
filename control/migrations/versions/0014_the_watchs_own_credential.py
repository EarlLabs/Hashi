"""The health watch's own credential on a transport.

WHAT: a ``probe_credentials`` table, one row per node transport.
WHY: the inside-level health check is a real client of each protocol and needs an
identity that no user holds and no subscription carries (M43, HW-11 to HW-13).
HOW: a table of its own, so no user count or link limit query can reach it.
"""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "probe_credentials",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("node_transport_id", sa.String(36), nullable=False),
        sa.Column("subject", sa.String(512), nullable=False),
        sa.Column("secrets", sa.String(4096), nullable=False),
        sa.Column("placed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["node_transport_id"], ["node_transports.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("node_transport_id"),
    )


def downgrade() -> None:
    op.drop_table("probe_credentials")
