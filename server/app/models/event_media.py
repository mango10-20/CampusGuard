"""事件媒体：对应 docs/03 §3.2 与 schema.sql 的 event_media 表。"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, SmallInteger, String, func
from sqlalchemy.dialects.mysql import BIGINT, INTEGER
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class EventMedia(Base):
    __tablename__ = "event_media"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("event.id", ondelete="CASCADE"), nullable=False
    )
    media_type: Mapped[str] = mapped_column(String(16), nullable=False)
    path: Mapped[str] = mapped_column(String(255), nullable=False)
    offset_sec: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    file_size: Mapped[int | None] = mapped_column(INTEGER(unsigned=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
