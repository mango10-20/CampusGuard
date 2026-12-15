"""责任区域路由（/api/v1/areas）：只做权限与入参转交，规则在 services/areas.py。"""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_permissions
from app.core.responses import ok
from app.models.user import User
from app.schemas.config import AreaIn
from app.services import areas as area_service

router = APIRouter(tags=["config"])


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("/areas")
def list_areas(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("camera:view")),
):
    """区域列表：含岗位账号、人员/摄像头数与 assignable 派发标记。"""
    return ok(area_service.list_areas(db))


@router.post("/areas")
def create_area(
    payload: AreaIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("camera:manage")),
):
    """新增区域（camera:manage）。"""
    return ok(area_service.create_area(db, current_user, payload, _client_ip(request)))


@router.put("/areas/{area_id}")
def update_area(
    area_id: int,
    payload: AreaIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("camera:manage")),
):
    """修改区域，含启用状态（camera:manage）。"""
    return ok(area_service.update_area(db, current_user, area_id, payload, _client_ip(request)))


@router.delete("/areas/{area_id}")
def delete_area(
    area_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("camera:manage")),
):
    """删除区域：区域内仍有摄像头时返回 40901（camera:manage）。"""
    area_service.delete_area(db, current_user, area_id, _client_ip(request))
    return ok(None)
