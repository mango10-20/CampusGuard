"""处置反馈：对应 docs/03 §4.3 与 schema.sql 的 disposal_feedback 表。"""

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text, func
from sqlalchemy.dialects.mysql import BIGINT
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class DisposalFeedback(Base):
    __tablename__ = "disposal_feedback"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("disposal_task.id", ondelete="CASCADE"), nullable=False
    )
    submitter_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("user.id", ondelete="RESTRICT"), nullable=False
    )
    staff_id: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("staff.id", ondelete="SET NULL"), nullable=True
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    result: Mapped[str | None] = mapped_column(String(64), nullable=True)
    media_paths: Mapped[list | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
