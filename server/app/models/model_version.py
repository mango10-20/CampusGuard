"""模型版本：对应 docs/03 §2.3 与 schema.sql 的 model_version 表。"""

from datetime import datetime

from sqlalchemy import JSON, DateTime, Numeric, SmallInteger, String, func
from sqlalchemy.dialects.mysql import INTEGER, TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class ModelVersion(Base):
    __tablename__ = "model_version"

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    model_type: Mapped[str] = mapped_column(String(16), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    weights_path: Mapped[str] = mapped_column(String(255), nullable=False)
    classes: Mapped[list] = mapped_column(JSON, nullable=False)
    imgsz: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="640")
    map50: Mapped[float | None] = mapped_column(Numeric(5, 4), nullable=True)
    map50_95: Mapped[float | None] = mapped_column(Numeric(5, 4), nullable=True)
    is_active: Mapped[int] = mapped_column(TINYINT, nullable=False, server_default="0")
    trained_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
