"""用户角色关联：user_id + role_id 联合主键（docs/03 §1.5）。"""

from sqlalchemy import ForeignKey
from sqlalchemy.dialects.mysql import BIGINT, SMALLINT
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class UserRole(Base):
    __tablename__ = "user_role"

    user_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    role_id: Mapped[int] = mapped_column(
        SMALLINT(unsigned=True), ForeignKey("role.id", ondelete="RESTRICT"), primary_key=True
    )
