"""日志路由（/api/v1/logs）：仅 log:view（admin）可查。"""

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_permissions
from app.core.responses import ok
from app.models.user import User
from app.services import logs as log_service

router = APIRouter(tags=["logs"])


@router.get("/logs")
def list_logs(
    module: str | None = Query(default=None),
    user_id: int | None = Query(default=None, alias="userId"),
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("log:view")),
):
    """操作日志：按 module/userId/start/end 过滤 + 分页（size 上限 100 在 service 内钳制）。"""
    data = log_service.list_logs(
        db,
        module=module,
        user_id=user_id,
        start=start,
        end=end,
        page=page,
        size=size,
    )
    return ok(data)
