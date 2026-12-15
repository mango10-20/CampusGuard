"""摄像头与检测范围路由（/api/v1/cameras*、/api/v1/regions*）。"""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_permissions
from app.core.responses import ok
from app.models.user import User
from app.schemas.config import CameraIn, CameraStatusIn, RegionIn, RegionUpdateIn
from app.services import cameras as camera_service

router = APIRouter(tags=["config"])


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("/cameras")
def list_cameras(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("camera:view")),
):
    """摄像头列表：含区域归属、在线状态、缩略图与派发可行性。"""
    return ok(camera_service.list_cameras(db))


@router.post("/cameras")
def create_camera(
    payload: CameraIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("camera:manage")),
):
    """新增摄像头；响应带 dispatchWarning（所属区域不可派发时提示）。"""
    return ok(camera_service.create_camera(db, current_user, payload, _client_ip(request)))


@router.put("/cameras/{camera_id}")
def update_camera(
    camera_id: int,
    payload: CameraIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("camera:manage")),
):
    """修改摄像头档案（不改 enabled/status）。"""
    return ok(camera_service.update_camera(db, current_user, camera_id, payload, _client_ip(request)))


@router.patch("/cameras/{camera_id}/status")
def toggle_camera_status(
    camera_id: int,
    payload: CameraStatusIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("camera:manage")),
):
    """启停分析：请求体 {"enabled": 0|1}，只改 camera.enabled，不改在线状态。"""
    return ok(camera_service.toggle_camera_status(db, current_user, camera_id, payload, _client_ip(request)))


@router.get("/cameras/{camera_id}/regions")
def list_regions(
    camera_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("camera:view")),
):
    """某路摄像头的检测范围（检测区域）列表。"""
    return ok(camera_service.list_regions(db, camera_id))


@router.post("/regions")
def create_region(
    payload: RegionIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("camera:manage")),
):
    """新增检测范围（归一化多边形）。"""
    return ok(camera_service.create_region(db, current_user, payload, _client_ip(request)))


@router.put("/regions/{region_id}")
def update_region(
    region_id: int,
    payload: RegionUpdateIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("camera:manage")),
):
    """修改检测范围。"""
    return ok(camera_service.update_region(db, current_user, region_id, payload, _client_ip(request)))


@router.delete("/regions/{region_id}")
def delete_region(
    region_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("camera:manage")),
):
    """删除检测范围（引用它的规则/事件 region_id 自动置空）。"""
    camera_service.delete_region(db, current_user, region_id, _client_ip(request))
    return ok(None)
