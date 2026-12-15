"""处置任务：对应 docs/03 §4.1 与 schema.sql 的 disposal_task 表。"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.dialects.mysql import BIGINT
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class DisposalTask(Base):
    __tablename__ = "disposal_task"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    task_no: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    event_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("event.id", ondelete="RESTRICT"), nullable=False
    )
    assigner_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("user.id", ondelete="RESTRICT"), nullable=False
    )
    assignee_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("user.id", ondelete="RESTRICT"), nullable=False
    )
    handler_staff_id: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("staff.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    priority: Mapped[str] = mapped_column(String(8), nullable=False, server_default="mid")
    deadline: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending_accept")
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )
