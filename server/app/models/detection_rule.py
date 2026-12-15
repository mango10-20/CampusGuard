"""检测规则：对应 docs/03 §2.5 与 schema.sql 的 detection_rule 表。"""

from datetime import datetime, time

from sqlalchemy import JSON, DateTime, ForeignKey, Numeric, SmallInteger, String, Time, func
from sqlalchemy.dialects.mysql import INTEGER, TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class DetectionRule(Base):
    __tablename__ = "detection_rule"

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    camera_id: Mapped[int] = mapped_column(
        INTEGER(unsigned=True), ForeignKey("camera.id", ondelete="CASCADE"), nullable=False
    )
    region_id: Mapped[int | None] = mapped_column(
        INTEGER(unsigned=True), ForeignKey("detection_region.id", ondelete="SET NULL"), nullable=True
    )
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    model_type: Mapped[str] = mapped_column(String(16), nullable=False)
    class_names: Mapped[list] = mapped_column(JSON, nullable=False)
    conf_threshold: Mapped[float] = mapped_column(Numeric(4, 3), nullable=False, server_default="0.400")
    confirm_frames: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    min_duration_sec: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="3")
    max_gap_frames: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="3")
    stationary_threshold_px: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    cooldown_sec: Mapped[int] = mapped_column(INTEGER, nullable=False, server_default="120")
    active_start: Mapped[time | None] = mapped_column(Time, nullable=True)
    active_end: Mapped[time | None] = mapped_column(Time, nullable=True)
    level_rules: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    enabled: Mapped[int] = mapped_column(TINYINT, nullable=False, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )
