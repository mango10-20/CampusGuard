"""人员路由（/api/v1/staff）：默认在岗选人数据源；includeDisabled=true 为人员档案查询（需 account:view）。"""

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, get_user_permissions, require_permissions
from app.core.exceptions import AppError
from app.core.responses import ok
from app.models.user import User
from app.schemas.accounts import StaffIn, StaffStatusIn
from app.services import staff as staff_service

router = APIRouter(tags=["staff"])


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("/staff")
def list_staff(
    area_id: int | None = Query(default=None, alias="areaId"),
    include_disabled: bool = Query(default=False, alias="includeDisabled"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """在岗人员列表（登录即可）；includeDisabled=true 需 account:view，返回含离职人员的完整档案。"""
    if include_disabled:
        if "account:view" not in get_user_permissions(db, current_user.id):
            raise AppError(40301, "无该操作权限", 403)
        return ok(staff_service.list_staff_manage(db, area_id))
    return ok(staff_service.list_staff(db, area_id))


@router.post("/staff")
def create_staff(
    payload: StaffIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("account:manage")),
):
    """新增人员（account:manage）：默认在职。"""
    return ok(staff_service.create_staff(db, current_user, payload, _client_ip(request)))


@router.put("/staff/{staff_id}")
def update_staff(
    staff_id: int,
    payload: StaffIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("account:manage")),
):
    """修改人员姓名/电话/常驻区域，不改在职状态（account:manage）。"""
    return ok(staff_service.update_staff(db, current_user, staff_id, payload, _client_ip(request)))


@router.patch("/staff/{staff_id}/status")
def set_staff_status(
    staff_id: int,
    payload: StaffStatusIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("account:manage")),
):
    """在职/离职切换（account:manage）：enabled 只能为 0/1。"""
    return ok(staff_service.set_staff_status(db, current_user, staff_id, payload, _client_ip(request)))
