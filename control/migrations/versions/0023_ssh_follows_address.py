"""Remember when registration defaulted the SSH destination.

WHAT: Store whether a draft address correction should move SSH too.
WHY: Matching addresses give no evidence of whether the operator supplied both.
HOW: Keep all existing destinations fixed, including equal ones.
"""

import sqlalchemy as sa
from alembic import op

revision = "0023_ssh_follows_address"
down_revision = "0022_node_role"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("nodes", sa.Column(
        "ssh_follows_address", sa.Boolean(), nullable=False, server_default=sa.false(),
    ))


def downgrade() -> None:
    op.drop_column("nodes", "ssh_follows_address")
