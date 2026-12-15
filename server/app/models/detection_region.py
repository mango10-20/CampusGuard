"""检测区域（画面多边形）：对应 docs/03 §2.2 与 schema.sql 的 detection_region 表。"""

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, SmallInteger, String, func
from sqlalchemy.dialects.mysql import INTEGER, TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class DetectionRegion(Base):
    __tablename__ = "detection_region"

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    camera_id: Mapped[int] = mapped_column(
        INTEGER(unsigned=True), ForeignKey("camera.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    region_type: Mapped[str] = mapped_column(String(32), nullable=False)
    points: Mapped[list] = mapped_column(JSON, nullable=False)
    buffer_px: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="8")
    enabled: Mapped[int] = mapped_column(TINYINT, nullable=False, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
