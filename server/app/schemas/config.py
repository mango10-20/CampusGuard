"""配置域（区域/摄像头/检测范围/规则）出入参：对外 JSON 用 camelCase。"""

from typing import Any

from app.schemas.events import CamelModel


class AreaIn(CamelModel):
    """责任区域新增/修改（POST/PUT /areas）：必填与长度校验在 service 里给出中文字段提示。"""

    code: str = ""
    name: str = ""
    description: str | None = None
    enabled: int = 1


class CameraIn(CamelModel):
    """摄像头新增/修改（POST/PUT /cameras）：不包含 enabled/status（启停走单独端点）。"""

    code: str = ""
    name: str = ""
    area_id: int | None = None
    scene: str | None = None
    source_type: int = 1
    source_path: str | None = None
    detect_path: str | None = None
    fps_original: int = 25


class CameraStatusIn(CamelModel):
    """摄像头分析开关（PATCH /cameras/{id}/status）：请求体 {"enabled": 0|1}。"""

    enabled: int


class RegionIn(CamelModel):
    """新增检测范围（POST /regions）：points 为归一化多边形顶点 [[x,y],...]。"""

    camera_id: int
    name: str = ""
    region_type: str = ""
    points: list[list[float]] | None = None
    buffer_px: int = 8
    enabled: int = 1


class RegionUpdateIn(CamelModel):
    """修改检测范围（PUT /regions/{id}）：不迁移摄像头。"""

    name: str = ""
    region_type: str = ""
    points: list[list[float]] | None = None
    buffer_px: int = 8
    enabled: int = 1


class RuleIn(CamelModel):
    """检测规则新增/修改（POST/PUT /rules）：详细校验在 services/rules.py。"""

    camera_id: int
    region_id: int | None = None
    event_type: str = ""
    model_type: str | None = None
    class_names: list[str] | None = None
    conf_threshold: float
    confirm_frames: int = 0
    min_duration_sec: int = 0
    max_gap_frames: int = 0
    stationary_threshold_px: int = 0
    cooldown_sec: int = 0
    active_start: str | None = None
    active_end: str | None = None
    level_rules: dict[str, Any] | None = None
    enabled: int = 1
