"""Approved Telegram accounts bind once to a User.

WHAT: add optional bot identities without changing existing users or their links.
WHY: authorization must use Telegram's numeric ID after initial username admission.
HOW: a separate table with unique account IDs and normalized admission usernames.
"""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "telegram_accounts",
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("username", sa.String(32), nullable=True),
        sa.Column("telegram_id", sa.BigInteger(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
        sa.UniqueConstraint("username"),
        sa.UniqueConstraint("telegram_id"),
        sa.CheckConstraint("telegram_id > 0", name="ck_telegram_account_id"),
    )


def downgrade() -> None:
    op.drop_table("telegram_accounts")
