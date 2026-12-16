"""事件路由（/api/v1/events*）：只做参数校验与调用，规则在 services。"""

from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_permissions
from app.core.responses import ok
from app.models.user import User
from app.schemas.events import ReviewIn
from app.services import events as event_service

router = APIRouter(tags=["events"])


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("/events")
def list_events(
    request: Request,
    status: str | None = Query(default=None),
    event_type: str | None = Query(default=None, alias="eventType"),
    level: str | None = Query(default=None),
    camera_id: int | None = Query(default=None, alias="cameraId"),
    start_time: datetime | None = Query(default=None, alias="startTime"),
    end_time: datetime | None = Query(default=None, alias="endTime"),
    keyword: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1),
    terminal: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("event:view")),
):
    """事件列表：多条件筛选 + 分页（size 上限 100 在 service 内钳制）；terminal=true 查终态历史。"""
    data = event_service.list_events(
        db,
        current_user,
        status=status,
        event_type=event_type,
        level=level,
        camera_id=camera_id,
        start_time=start_time,
        end_time=end_time,
        keyword=keyword,
        terminal=terminal,
        page=page,
        size=size,
        ip=_client_ip(request),
    )
    return ok(data)


@router.get("/events/{event_id}")
def get_event(
    event_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("event:view")),
):
    """事件详情：含 media 与 reviews；岗位账号跨区域返回 40301。"""
    return ok(event_service.get_event(db, current_user, event_id))


@router.get("/events/{event_id}/timeline")
def get_event_timeline(
    event_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("event:view")),
):
    """事件时间线：复核、任务、反馈按时间升序合并。"""
    return ok(event_service.get_timeline(db, current_user, event_id))


@router.post("/events/{event_id}/review")
def review_event(
    event_id: int,
    body: ReviewIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("event:review")),
):
    """人工复核（T1–T3）：有效自动派发/待派发，无效误报归档。"""
    return ok(event_service.review_event(db, current_user, event_id, body, _client_ip(request)))
