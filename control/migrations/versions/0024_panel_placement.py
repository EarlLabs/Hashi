"""WHAT: Store the display-only panel host for Overview.
WHY:  Installations start without a declaration, even with registered nodes.
HOW:  Remove the declaration if its machine disappears. Only an explicit
      separate-host choice creates a row with a null node id.
"""

import sqlalchemy as sa
from alembic import op

revision = "0024_panel_placement"
down_revision = "0023_ssh_follows_address"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "panel_placement",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("node_id", sa.String(36), sa.ForeignKey("nodes.id", ondelete="CASCADE")),
        sa.CheckConstraint("id = 1", name="ck_panel_placement_singleton"),
    )


def downgrade() -> None:
    op.drop_table("panel_placement")
