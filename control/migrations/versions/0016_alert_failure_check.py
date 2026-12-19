"""WHAT: Add the triggering check and level to pending alerts.
WHY: Later probe results can change before delivery.
HOW: Add nullable columns so existing rows remain readable."""

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("health_alerts", sa.Column("failed_check", sa.String(32)))
    op.add_column("health_alerts", sa.Column("failed_level", sa.String(16)))


def downgrade() -> None:
    op.drop_column("health_alerts", "failed_level")
    op.drop_column("health_alerts", "failed_check")
