"""Store the default active-link limit independently of user overrides."""

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    table = op.create_table(
        "link_defaults",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("link_limit", sa.Integer, nullable=False),
        sa.CheckConstraint("id = 1", name="ck_link_defaults_singleton"),
        sa.CheckConstraint("link_limit > 0", name="ck_link_defaults_positive"),
    )
    op.bulk_insert(table, [{"id": 1, "link_limit": 15}])


def downgrade() -> None:
    op.drop_table("link_defaults")
