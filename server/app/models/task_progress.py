"""任务进度流水：对应 docs/03 §4.2 与 schema.sql 的 task_progress 表。"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.dialects.mysql import BIGINT
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class TaskProgress(Base):
    __tablename__ = "task_progress"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("disposal_task.id", ondelete="CASCADE"), nullable=False
    )
    operator_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("user.id", ondelete="RESTRICT"), nullable=False
    )
    staff_id: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("staff.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    to_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    content: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
