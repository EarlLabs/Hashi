"""Store user and subscription node selections.

WHAT: Add two explicit modes and their named nodes.
WHY: Existing users follow new public nodes and each link follows its user.
HOW: True defaults preserve both behaviours. Primary access follows the existing
     nodes.owner_user_id directly, so no permanent secondary grant is copied.
"""

import sqlalchemy as sa
from alembic import op

revision = "0021_node_scopes"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("all_public", sa.Boolean(), nullable=False,
                                    server_default=sa.true()))
    op.add_column("subscriptions", sa.Column("inherit_scope", sa.Boolean(), nullable=False,
                                            server_default=sa.true()))
    op.create_table(
        "user_node_grants",
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("node_id", sa.String(36), sa.ForeignKey("nodes.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("private", sa.Boolean(), nullable=False),
    )
    op.create_table(
        "subscription_nodes",
        sa.Column("subscription_id", sa.String(36),
                  sa.ForeignKey("subscriptions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("node_id", sa.String(36), sa.ForeignKey("nodes.id", ondelete="CASCADE"),
                  primary_key=True),
    )


def downgrade() -> None:
    # Dropping a restriction would silently widen access on the next grant.
    if op.get_bind().scalar(sa.text("""
        SELECT EXISTS (SELECT FROM users WHERE NOT all_public)
            OR EXISTS (SELECT FROM subscriptions WHERE NOT inherit_scope)
            OR EXISTS (SELECT FROM user_node_grants)
    """)):
        raise RuntimeError("Restore default node access before downgrading.")
    op.drop_table("subscription_nodes")
    op.drop_table("user_node_grants")
    op.drop_column("subscriptions", "inherit_scope")
    op.drop_column("users", "all_public")
