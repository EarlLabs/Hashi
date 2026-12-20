"""Bind an entry listener to its dedicated hop.

WHAT: Record dedicated hop ends and the user-facing row bound to the near end.
WHY: A far node may change ownership without becoming the shared exit.
HOW: Existing rows stay ordinary. Removing the near end also removes its listener.
"""

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("node_transports", sa.Column(
        "dedicated", sa.Boolean(), nullable=False, server_default="false"
    ))
    op.add_column("node_transports", sa.Column("bound_hop_id", sa.String(36)))
    op.create_check_constraint(
        "ck_entry_row_binding", "node_transports",
        "(purpose = 'users' AND dedicated) = (bound_hop_id IS NOT NULL)",
    )
    op.create_foreign_key(
        "fk_entry_row_bound_hop", "node_transports", "node_transports",
        ["bound_hop_id"], ["id"], ondelete="CASCADE",
    )
    op.create_unique_constraint("uq_entry_row_bound_hop", "node_transports", ["bound_hop_id"])


def downgrade() -> None:
    if op.get_bind().scalar(sa.text(
        "SELECT EXISTS (SELECT 1 FROM node_transports WHERE dedicated OR bound_hop_id IS NOT NULL)"
    )):
        raise RuntimeError("remove dedicated routes before downgrading")
    op.drop_constraint("ck_entry_row_binding", "node_transports", type_="check")
    op.drop_constraint("uq_entry_row_bound_hop", "node_transports", type_="unique")
    op.drop_constraint("fk_entry_row_bound_hop", "node_transports", type_="foreignkey")
    op.drop_column("node_transports", "bound_hop_id")
    op.drop_column("node_transports", "dedicated")
