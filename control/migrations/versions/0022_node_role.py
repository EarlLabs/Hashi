"""Remember a node's intended role before its first hop.

WHAT: Store an optional Entry or Leaf declaration.
WHY: A listener alone cannot distinguish an entry from a direct exit.
HOW: Leave older rows unset so existing placements determine their roles.
"""

import sqlalchemy as sa
from alembic import op

revision = "0022_node_role"
down_revision = "0021_node_scopes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("nodes", sa.Column("declared_role", sa.String(5), nullable=True))
    op.create_check_constraint(
        "ck_node_role", "nodes", "declared_role IN ('Entry', 'Leaf')"
    )


def downgrade() -> None:
    op.drop_constraint("ck_node_role", "nodes", type_="check")
    op.drop_column("nodes", "declared_role")
