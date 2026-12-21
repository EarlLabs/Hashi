"""WHAT: The operator's placement of the admin monitor on the fleet map.
WHY:  A separate host has no registered machine to reference.
HOW:  No row means undeclared. A row with a null reference means separate.
"""

from sqlalchemy import CheckConstraint, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from control.app.models.base import Base


class PanelPlacement(Base):
    __tablename__ = "panel_placement"
    __table_args__ = (CheckConstraint("id = 1", name="ck_panel_placement_singleton"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    node_id: Mapped[str | None] = mapped_column(ForeignKey("nodes.id", ondelete="CASCADE"))
