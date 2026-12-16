"""疑似事件：对应 docs/03 §3.1 与 schema.sql 的 event 表。"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, String, func
from sqlalchemy.dialects.mysql import BIGINT, DATETIME as MYSQL_DATETIME, INTEGER
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Event(Base):
    __tablename__ = "event"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    event_no: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    event_key: Mapped[str | None] = mapped_column(String(160), nullable=True)
    camera_id: Mapped[int] = mapped_column(
        INTEGER(unsigned=True), ForeignKey("camera.id", ondelete="RESTRICT"), nullable=False
    )
    region_id: Mapped[int | None] = mapped_column(
        INTEGER(unsigned=True), ForeignKey("detection_region.id", ondelete="SET NULL"), nullable=True
    )
    rule_id: Mapped[int | None] = mapped_column(
        INTEGER(unsigned=True), ForeignKey("detection_rule.id", ondelete="SET NULL"), nullable=True
    )
    model_version_id: Mapped[int | None] = mapped_column(
        INTEGER(unsigned=True), ForeignKey("model_version.id", ondelete="SET NULL"), nullable=True
    )
    target_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    event_level: Mapped[str] = mapped_column(String(8), nullable=False, server_default="mid")
    start_time: Mapped[datetime] = mapped_column(MYSQL_DATETIME(fsp=3), nullable=False)
    end_time: Mapped[datetime | None] = mapped_column(MYSQL_DATETIME(fsp=3), nullable=True)
    duration_sec: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    confidence: Mapped[float | None] = mapped_column(Numeric(4, 3), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    snapshot_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )
