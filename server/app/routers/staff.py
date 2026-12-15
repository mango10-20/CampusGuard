"""人员路由（/api/v1/staff）：复核等动作选人下拉的数据源。"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.responses import ok
from app.models.user import User
from app.services import staff as staff_service

router = APIRouter(tags=["staff"])


@router.get("/staff")
def list_staff(
    area_id: int | None = Query(default=None, alias="areaId"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """在岗人员列表（登录即可访问）：支持 areaId 过滤，仅返回 enabled=1。"""
    return ok(staff_service.list_staff(db, area_id))
