"""账号路由（/api/v1/users）：本切片只提供只读列表，账号增删改留后续切片。"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_permissions
from app.core.responses import ok
from app.models.user import User
from app.services import users as user_service

router = APIRouter(tags=["users"])


@router.get("/users")
def list_users(
    keyword: str | None = Query(default=None),
    role: str | None = Query(default=None),
    status: int | None = Query(default=None),
    account_type: str | None = Query(default=None, alias="accountType"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("account:view")),
):
    """账号列表（只读）：支持 keyword/role/status/accountType 过滤与分页。"""
    data = user_service.list_users(
        db,
        keyword=keyword,
        role=role,
        status=status,
        account_type=account_type,
        page=page,
        size=size,
    )
    return ok(data)
