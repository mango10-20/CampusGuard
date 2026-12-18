"""ORM 模型导出：auth 6 表 + 事件域与派发所需 10 表 + 检测任务 1 表。"""

from app.models.area import Area
from app.models.base import Base
from app.models.camera import Camera
from app.models.detection_task import DetectionTask
from app.models.detection_region import DetectionRegion
from app.models.detection_rule import DetectionRule
from app.models.disposal_feedback import DisposalFeedback
from app.models.disposal_task import DisposalTask
from app.models.event import Event
from app.models.event_media import EventMedia
from app.models.event_review import EventReview
from app.models.model_version import ModelVersion
from app.models.role import Role
from app.models.staff import Staff
from app.models.system_log import SystemLog
from app.models.task_progress import TaskProgress
from app.models.user import User
from app.models.user_role import UserRole

__all__ = [
    "Base",
    "User",
    "Role",
    "UserRole",
    "Staff",
    "Area",
    "SystemLog",
    "Camera",
    "DetectionTask",
    "DetectionRegion",
    "ModelVersion",
    "DetectionRule",
    "Event",
    "EventMedia",
    "EventReview",
    "DisposalTask",
    "TaskProgress",
    "DisposalFeedback",
]
