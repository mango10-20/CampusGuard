"""认证业务规则：登录与锁定、当前用户信息、退出、修改密码（router 只做参数校验与调用）。"""

import math
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.security import create_access_token, hash_password, verify_password
from app.models.role import Role
from app.models.system_log import SystemLog
from app.models.user import User
from app.models.user_role import UserRole
from app.schemas.auth import LoginOut, MeOut, UserOut


def _to_local_iso(value: datetime) -> str:
    """数据库 naive 本地时间 -> 带时区的 ISO 8601（如 +08:00）。"""
    return value.astimezone().isoformat(timespec="seconds")


def _lock_error(prefix: str, locked_until: datetime, now: datetime) -> AppError:
    """构造 42301：message 带剩余分钟，data 带 lockedUntil。"""
    remain = max(1, math.ceil((locked_until - now).total_seconds() / 60))
    return AppError(
        42301,
        f"{prefix}，请 {remain} 分钟后再试",
        423,
        {"lockedUntil": _to_local_iso(locked_until)},
    )


def _load_roles(db: Session, user_id: int) -> tuple[list[str], list[str]]:
    """查用户的角色代码与合并去重后的权限点（按 role.id 稳定排序）。"""
    rows = db.execute(
        select(Role.code, Role.permissions)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == user_id)
        .order_by(Role.id)
    ).all()
    roles = [row.code for row in rows]
    permissions: list[str] = []
    for row in rows:
        for code in row.permissions or []:
            if code not in permissions:
                permissions.append(code)
    return roles, permissions


def build_user_payload(db: Session, user: User) -> UserOut:
    """登录与 /auth/me 共用的用户信息装配（docs/04 §2 的 user 结构）。"""
    roles, permissions = _load_roles(db, user.id)
    is_post = user.account_type == "post"
    return UserOut(
        id=user.id,
        username=user.username,
        real_name=user.real_name,
        account_type=user.account_type,
        area_id=user.area_id,
        # 岗位账号不绑自然人：staffId 恒为 null，操作时由前端选人
        staff_id=None if is_post else user.staff_id,
        need_select_staff=is_post,
        dept=user.dept,
        roles=roles,
        permissions=permissions,
        must_change_pwd=bool(user.must_change_pwd),
    )


def login(db: Session, username: str, password: str, ip: str | None) -> LoginOut:
    """账号密码登录：锁定、停用、失败计数与成功清零（docs/05 §3）。"""
    # FOR UPDATE 串行化同一账号的并发尝试，避免失败计数丢更新绕过 5 次上限
    user = db.execute(
        select(User)
        .where(User.username == username, User.deleted_at.is_(None))
        .with_for_update()
    ).scalar_one_or_none()
    if user is None:
        db.rollback()
        raise AppError(40101, "用户名或密码错误", 401)

    now = datetime.now()  # 与 DATETIME 列一致，用服务器本地时间
    if user.status == 0:
        db.rollback()
        raise AppError(40903, "账号已停用，请联系管理员", 409)

    if user.locked_until is not None:
        if user.locked_until > now:
            locked_until = user.locked_until
            db.rollback()  # 释放行锁，无变更
            raise _lock_error("账号已锁定", locked_until, now)
        # 锁定已到期：失败计数从 0 重新累计
        user.fail_count = 0
        user.locked_until = None

    if not verify_password(password, user.password_hash):
        user.fail_count = (user.fail_count or 0) + 1
        if user.fail_count >= settings.login_max_fail:
            user.locked_until = now + timedelta(minutes=settings.login_lock_minutes)
            locked_until = user.locked_until
            db.commit()  # 锁定状态必须落库后再返回错误
            raise _lock_error(
                f"连续 {settings.login_max_fail} 次密码错误，账号已锁定 {settings.login_lock_minutes} 分钟",
                locked_until,
                now,
            )
        db.commit()  # 失败计数落库
        raise AppError(40101, "用户名或密码错误", 401)

    # 登录成功：清零失败计数并记录最近登录
    user.fail_count = 0
    user.locked_until = None
    user.last_login_at = now
    user.last_login_ip = ip
    db.commit()
    token = create_access_token(user.id)
    return LoginOut(token=token, expires_in=settings.jwt_expire_seconds, user=build_user_payload(db, user))


def get_me(db: Session, user: User) -> MeOut:
    """当前登录用户信息（实时从库中角色与账号读取）。"""
    return MeOut(user=build_user_payload(db, user))


def logout(db: Session, user: User, ip: str | None) -> None:
    """退出登录：无状态 JWT 不维护黑名单，只写操作日志。"""
    db.add(SystemLog(user_id=user.id, module="auth", action="auth.logout", ip=ip, success=1))
    db.commit()


def change_password(
    db: Session, user: User, old_password: str, new_password: str, ip: str | None
) -> None:
    """修改自己的密码：校验旧密码与新密码规则，更新哈希并写日志。"""
    if not verify_password(old_password, user.password_hash):
        raise AppError(40001, "参数校验失败：旧密码不正确", 400)
    if new_password == old_password:
        raise AppError(40001, "参数校验失败：新密码不能与旧密码相同", 400)
    if len(new_password.encode("utf-8")) > 72:
        raise AppError(40001, "参数校验失败：新密码过长", 400)
    user.password_hash = hash_password(new_password)
    user.must_change_pwd = 0
    db.add(SystemLog(user_id=user.id, module="auth", action="auth.password_change", ip=ip, success=1))
    db.commit()
