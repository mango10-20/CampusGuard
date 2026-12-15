"""复核与复查记录：对应 docs/03 §3.3 与 schema.sql 的 event_review 表。"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.dialects.mysql import BIGINT
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class EventReview(Base):
    __tablename__ = "event_review"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("event.id", ondelete="CASCADE"), nullable=False
    )
    reviewer_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("user.id", ondelete="RESTRICT"), nullable=False
    )
    staff_id: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("staff.id", ondelete="SET NULL"), nullable=True
    )
    review_type: Mapped[str] = mapped_column(String(16), nullable=False)
    result: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
