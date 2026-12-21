"""Add device bypass to individual listeners.

Keep existing imports plain by defaulting all rows to off. Older readers
cannot decode the new audit actions, so allow them to expire before rollback.
"""

import sqlalchemy as sa
from alembic import op

revision = "0026_device_bypass"
down_revision = "0025_hop_machine_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "node_transports",
        sa.Column("device_bypass", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.execute("LOCK TABLE node_transports, audit_entries IN ACCESS EXCLUSIVE MODE")
    if op.get_bind().scalar(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM audit_entries WHERE action IN "
            "('device-bypass-on','device-bypass-off'))"
        )
    ):
        raise RuntimeError("wait for device bypass audit entries to expire before downgrading")
    op.drop_column("node_transports", "device_bypass")
