"""Store the operator's provider and country labels for the fleet map.

A host address cannot identify its provider reliably. Leave existing labels
unknown and accept the optional value when registering a node.
"""

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("nodes", sa.Column("country", sa.String(2), nullable=True))
    op.add_column("nodes", sa.Column("provider", sa.String(60), nullable=True))


def downgrade() -> None:
    op.drop_column("nodes", "country")
    op.drop_column("nodes", "provider")
