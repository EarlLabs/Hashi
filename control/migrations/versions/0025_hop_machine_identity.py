"""Keep a TCP hop identity on its paired relay records.

Existing pairs need no new material. Leave the column nullable and guard
against dropping a live identity while a concurrent hop is being created.
"""

import sqlalchemy as sa
from alembic import op

revision = "0025_hop_machine_identity"
down_revision = "0024_panel_placement"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("node_transports", sa.Column("hop_machine_id", sa.String(512)))


def downgrade() -> None:
    op.execute("LOCK TABLE node_transports IN ACCESS EXCLUSIVE MODE")
    if op.get_bind().scalar(sa.text(
        "SELECT EXISTS (SELECT 1 FROM node_transports WHERE hop_machine_id IS NOT NULL)"
    )):
        raise RuntimeError("remove TCP hops before downgrading")
    op.drop_column("node_transports", "hop_machine_id")
