"""算法检测服务上报与健康检查出入参（docs/04 §8）：对外 JSON 用 camelCase。"""

from datetime import datetime
from typing import Literal

from pydantic import Field

from app.schemas.events import CamelModel


class InferEventIn(CamelModel):
    """POST /infer/events 请求体：细粒度取值范围与路径安全在 services/infer.py 校验并给中文提示。"""

    event_key: str = Field(min_length=1, max_length=160)
    camera_code: str = Field(min_length=1, max_length=32)
    rule_id: int
    region_id: int | None = None
    model_version_id: int | None = None
    event_type: str = Field(min_length=1, max_length=32)
    event_level: str | None = None
    target_id: str | None = Field(default=None, max_length=32)
    state: Literal["open", "update", "close"]
    start_time: datetime
    end_time: datetime | None = None
    duration_sec: int = Field(default=0, ge=0)
    confidence: float | None = Field(default=None, ge=0, le=1)
    bbox: list[float] | None = None
    snapshot_path: str | None = None
    clip_path: str | None = None
    camera_online: bool | None = None


class HeartbeatIn(CamelModel):
    """POST /infer/heartbeat 请求体：长度与空白校验在 services/infer.py 给出 40001。"""

    camera_code: str = ""
