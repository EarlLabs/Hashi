"""Owner-approved Telegram identities, separate from VPN credentials.

WHAT: an approved username and its once-bound Telegram account ID point to one User.
WHY: usernames can change; a bound account must never be reassigned by a username match.
HOW: nullable, unique BIGINT ID for pending invitations; unique normalized username.
"""

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from control.app.models.base import Base


class TelegramAccount(Base):
    __tablename__ = "telegram_accounts"
    __table_args__ = (CheckConstraint("telegram_id > 0", name="ck_telegram_account_id"),)

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    username: Mapped[str | None] = mapped_column(String(32), unique=True, nullable=True)
    telegram_id: Mapped[int | None] = mapped_column(BigInteger, unique=True, nullable=True)
