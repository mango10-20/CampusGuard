"""认证路由：/api/v1/auth/{login,logout,me,password}（docs/04 §2）。只做参数校验与调用，规则在 services。"""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.responses import ok
from app.models.user import User
from app.schemas.auth import LoginIn, PasswordChangeIn
from app.services import auth as auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.post("/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    """登录（公开端点）：成功返回 token 与 user。"""
    return ok(auth_service.login(db, body.username, body.password, _client_ip(request)))


@router.post("/logout")
def logout(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """退出登录（需登录）：写 system_log。"""
    auth_service.logout(db, current_user, _client_ip(request))
    return ok(None)


@router.get("/me")
def me(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """当前用户与权限点（需登录）。"""
    return ok(auth_service.get_me(db, current_user))


@router.post("/password")
def change_password(
    body: PasswordChangeIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """修改自己的密码（需登录）。"""
    auth_service.change_password(
        db, current_user, body.old_password, body.new_password, _client_ip(request)
    )
    return ok(None)
