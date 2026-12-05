"""Users own independently revocable links.

WHAT: per-user limits, link labels and credential ownership by subscription.
WHY: existing URLs and encrypted material must survive the change unchanged.
HOW: attach each user's credentials to their existing live link. Refuse ambiguous
     legacy data instead of silently assigning a working credential to the wrong URL.
"""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    ambiguous = connection.scalar(
        sa.text("""
        SELECT count(*) FROM users u
        WHERE EXISTS (SELECT 1 FROM credentials c WHERE c.user_id = u.id)
        AND (SELECT count(*) FROM subscriptions s
             WHERE s.user_id = u.id AND s.revoked_at IS NULL) <> 1
    """)
    )
    if ambiguous:
        raise RuntimeError(
            "Cannot assign legacy credentials: each user holding credentials must have "
            "exactly one live subscription. Reconcile those records before upgrading; "
            "no URLs or credentials have been changed."
        )
    op.add_column("users", sa.Column("link_limit", sa.Integer(), nullable=True))
    op.create_check_constraint("ck_user_link_limit", "users", "link_limit > 0")
    op.add_column(
        "subscriptions",
        sa.Column("label", sa.String(64), nullable=False, server_default="First link"),
    )
    op.add_column("credentials", sa.Column("subscription_id", sa.String(36), nullable=True))
    connection.execute(
        sa.text("""
        UPDATE credentials c SET subscription_id = (
            SELECT s.id FROM subscriptions s
            WHERE s.user_id = c.user_id AND s.revoked_at IS NULL
        )
    """)
    )
    op.alter_column("credentials", "subscription_id", nullable=False)
    op.create_foreign_key(
        "fk_credentials_subscription_id_subscriptions",
        "credentials",
        "subscriptions",
        ["subscription_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index("ix_credentials_subscription_id", "credentials", ["subscription_id"])
    op.drop_constraint("uq_user_node_transport", "credentials", type_="unique")
    op.create_unique_constraint(
        "uq_subscription_node_transport", "credentials", ["subscription_id", "node_transport_id"]
    )


def downgrade():
    # An old binary would give every URL the same device credentials. Refuse data
    # loss, including multiple empty links created before any node was serving.
    connection = op.get_bind()
    if connection.scalar(
        sa.text("""
        SELECT count(*) FROM (
            SELECT user_id FROM subscriptions WHERE revoked_at IS NULL
            GROUP BY user_id HAVING count(*) > 1
        ) multiple
    """)
    ):
        raise RuntimeError("Revoke extra links before downgrading to one link per user.")
    op.drop_constraint("uq_subscription_node_transport", "credentials", type_="unique")
    op.create_unique_constraint(
        "uq_user_node_transport", "credentials", ["user_id", "node_transport_id"]
    )
    op.drop_index("ix_credentials_subscription_id", table_name="credentials")
    op.drop_constraint(
        "fk_credentials_subscription_id_subscriptions", "credentials", type_="foreignkey"
    )
    op.drop_column("credentials", "subscription_id")
    op.drop_column("subscriptions", "label")
    op.drop_constraint("ck_user_link_limit", "users", type_="check")
    op.drop_column("users", "link_limit")
    connection.execute(
        sa.text("""
        DELETE FROM audit_entries
        WHERE action IN ('link-added', 'link-revoked', 'user-link-limit-set')
    """)
    )
