"""鉴权依赖：从 Authorization 头解析 JWT、回查账号状态、校验权限点。"""

from typing import Optional

import jwt
from fastapi import Depends, Header
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.exceptions import AppError
from app.core.security import decode_token
from app.models.role import Role
from app.models.user import User
from app.models.user_role import UserRole


def _unauthorized() -> AppError:
    return AppError(40101, "未登录或登录已失效", 401)


def get_current_user(
    db: Session = Depends(get_db),
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
) -> User:
    """校验 Bearer token 并返回 ORM User；缺/坏 token→40101，过期→40102。"""
    if not authorization:
        raise _unauthorized()
    parts = authorization.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise _unauthorized()
    try:
        payload = decode_token(parts[1])
    except jwt.ExpiredSignatureError:
        raise AppError(40102, "登录已过期，请重新登录", 401)
    except jwt.InvalidTokenError:
        raise _unauthorized()
    try:
        user_id = int(payload.get("sub"))
    except (TypeError, ValueError):
        raise _unauthorized()
    user = db.get(User, user_id)
    # 每次回查：不存在、已逻辑删除、已停用的账号，旧 token 立即失效（docs/05 §3）
    if user is None or user.deleted_at is not None or user.status != 1:
        raise _unauthorized()
    return user


def get_user_permissions(db: Session, user_id: int) -> list[str]:
    """按角色顺序合并去重权限点（权限点每次实时取，不写进 token）。"""
    rows = (
        db.execute(
            select(Role.permissions)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(UserRole.user_id == user_id)
            .order_by(Role.id)
        )
        .scalars()
        .all()
    )
    merged: list[str] = []
    for permissions in rows:
        for code in permissions or []:
            if code not in merged:
                merged.append(code)
    return merged


def require_permissions(*codes: str):
    """权限点依赖工厂：缺少任一权限点返回 40301，供后续业务切片直接挂到路由上。"""

    def checker(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> User:
        granted = set(get_user_permissions(db, current_user.id))
        missing = [code for code in codes if code not in granted]
        if missing:
            raise AppError(40301, "无该操作权限", 403)
        return current_user

    return checker
