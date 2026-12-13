"""A node can belong to one user.

WHAT: add ``nodes.owner_user_id``, nullable, referencing ``users.id``.
WHY: the owner wants a node granted to one person only — absent from everyone else's
     subscription and refusing everyone else's connections.
HOW: NULL for every existing row, which is exactly "everyone", so no row changes meaning.
"""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("nodes", sa.Column("owner_user_id", sa.String(36), nullable=True))
    op.create_foreign_key(
        "fk_nodes_owner_user_id_users", "nodes", "users", ["owner_user_id"], ["id"],
        ondelete="RESTRICT",
    )
    op.create_index("ix_nodes_owner_user_id", "nodes", ["owner_user_id"])


def downgrade() -> None:
    op.drop_index("ix_nodes_owner_user_id", table_name="nodes")
    op.drop_constraint("fk_nodes_owner_user_id_users", "nodes", type_="foreignkey")
    op.drop_column("nodes", "owner_user_id")
