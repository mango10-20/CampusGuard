"""账号路由（/api/v1/users、/roles）：只做权限与入参转交，规则在 services/users.py（docs/04 §3）。"""

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_permissions
from app.core.responses import ok
from app.models.user import User
from app.schemas.accounts import ResetPasswordIn, UserCreateIn, UserStatusIn, UserUpdateIn
from app.services import users as user_service

router = APIRouter(tags=["users"])


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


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
    """账号列表：支持 keyword/role/status/accountType 过滤与分页。"""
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


@router.post("/users")
def create_user(
    payload: UserCreateIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("account:manage")),
):
    """新增账号：个人账号必须绑定人员，岗位账号必须指定区域（同区域启用唯一 40904）。"""
    return ok(user_service.create_user(db, current_user, payload, _client_ip(request)))


@router.get("/users/{user_id}")
def get_user_detail(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("account:view")),
):
    """账号详情：不存在或已删除返回 40401。"""
    return ok(user_service.get_user_detail(db, user_id))


@router.put("/users/{user_id}")
def update_user(
    user_id: int,
    payload: UserUpdateIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("account:manage")),
):
    """修改账号资料与角色：username/accountType 不可改；岗位账号改区域校验 40904。"""
    return ok(user_service.update_user(db, current_user, user_id, payload, _client_ip(request)))


@router.patch("/users/{user_id}/status")
def set_user_status(
    user_id: int,
    payload: UserStatusIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("account:manage")),
):
    """启用/停用账号：不可停用当前登录账号（40901）；停用后旧 token 失效。"""
    return ok(user_service.set_user_status(db, current_user, user_id, payload, _client_ip(request)))


@router.post("/users/{user_id}/reset-password")
def reset_user_password(
    user_id: int,
    request: Request,
    payload: ResetPasswordIn | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("account:manage")),
):
    """重置密码：省略 password 用默认 Campus@123，置 must_change_pwd=1 并解锁。"""
    return ok(user_service.reset_user_password(db, current_user, user_id, payload, _client_ip(request)))


@router.delete("/users/{user_id}")
def delete_user(
    user_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("account:manage")),
):
    """逻辑删除账号：当前账号（40901）或存在关联记录（40901）时拒绝。"""
    user_service.delete_user(db, current_user, user_id, _client_ip(request))
    return ok(None)


@router.get("/roles")
def list_roles(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("account:view")),
):
    """角色字典（只读）：供账号管理页角色筛选与表单使用。"""
    return ok(user_service.list_roles(db))
