"""摄像头档案：对应 docs/03 §2.1 与 schema.sql 的 camera 表。"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, SmallInteger, String, func
from sqlalchemy.dialects.mysql import INTEGER, TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Camera(Base):
    __tablename__ = "camera"

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    area_id: Mapped[int | None] = mapped_column(
        INTEGER(unsigned=True), ForeignKey("area.id", ondelete="SET NULL"), nullable=True
    )
    scene: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source_type: Mapped[int] = mapped_column(TINYINT, nullable=False, server_default="1")
    source_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    detect_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    fps_original: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="25")
    status: Mapped[int] = mapped_column(TINYINT, nullable=False, server_default="0")
    last_heartbeat: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    thumb_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    enabled: Mapped[int] = mapped_column(TINYINT, nullable=False, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )
