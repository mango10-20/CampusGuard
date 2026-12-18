"""检测任务出入参（docs/04 §4.x）：对外 JSON 用 camelCase，与 CamelModel 一致。"""

from datetime import datetime
from typing import Literal

from pydantic import Field

from app.schemas.events import CamelModel

TaskStatus = Literal["pending", "queued", "running", "done", "failed"]


class DetectionTaskOut(CamelModel):
    """任务查询响应条目：字段与 docs/04 §4.x 一致。"""

    task_id: int
    camera_id: int
    camera_code: str
    status: TaskStatus
    event_count: int
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error_message: str | None = None
    source_path: str | None = None


class UploadVideoOut(CamelModel):
    """上传成功响应：只回传任务 id 与落盘信息，不含账号或令牌。"""

    task_id: int
    source_path: str
    file_name: str
    file_size: int
    status: TaskStatus = "pending"


class NextTaskOut(CamelModel):
    """算法领取任务响应：含摄像头编号、原始视频路径与推理所需规则配置。"""

    task_id: int
    camera_id: int
    camera_code: str
    source_path: str
    rules: list[dict] = Field(default_factory=list)


class FinishTaskIn(CamelModel):
    """算法完成回执：eventCount 必填含 0，errorMessage 可选，非空即失败。"""

    event_count: int = Field(ge=0)
    error_message: str | None = Field(default=None, max_length=500)
