"""账号查询与账号管理写入（docs/04 §3）：列表/详情/角色字典、个人与岗位账号增改启停、重置密码与逻辑删除。"""

from datetime import datetime

from sqlalchemy import delete, exists, func, or_, select
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.core.security import hash_password
from app.models.area import Area
from app.models.disposal_feedback import DisposalFeedback
from app.models.disposal_task import DisposalTask
from app.models.event_review import EventReview
from app.models.role import Role
from app.models.staff import Staff
from app.models.system_log import SystemLog
from app.models.task_progress import TaskProgress
from app.models.user import User
from app.models.user_role import UserRole
from app.schemas.accounts import ResetPasswordIn, UserCreateIn, UserStatusIn, UserUpdateIn
from app.services.events import to_local_iso

# 重置密码未显式传入新密码时的默认初始密码（docs/04 §3）
DEFAULT_RESET_PASSWORD = "Campus@123"


def _bad(message: str) -> AppError:
    """参数校验失败统一 40001，message 指出具体字段。"""
    return AppError(40001, f"参数校验失败：{message}", 400)


def write_account_log(
    db: Session,
    *,
    user_id: int,
    action: str,
    target_type: str,
    target_id: str,
    detail: dict | None,
    ip: str | None,
) -> None:
    """账号/人员域统一写 system_log（module=account），由调用方在本事务内提交；detail 不含密码。"""
    db.add(
        SystemLog(
            user_id=user_id,
            module="account",
            action=action,
            target_type=target_type,
            target_id=target_id,
            detail=detail,
            ip=ip,
            success=1,
        )
    )


def _role_info_map(db: Session, user_ids: list[int]) -> dict[int, list[tuple[int, str, list]]]:
    """批量取账号角色：按 Role.id 升序，返回 {user_id: [(role_id, code, permissions), ...]}。"""
    result: dict[int, list[tuple[int, str, list]]] = {}
    if not user_ids:
        return result
    rows = db.execute(
        select(UserRole.user_id, Role.id, Role.code, Role.permissions)
        .join(Role, Role.id == UserRole.role_id)
        .where(UserRole.user_id.in_(user_ids))
        .order_by(Role.id)
    ).all()
    for user_id, role_id, code, permissions in rows:
        result.setdefault(user_id, []).append((role_id, code, permissions))
    return result


def _serialize_user(
    user: User,
    roles: list[tuple[int, str, list]],
    *,
    area_name: str | None = None,
    staff_name: str | None = None,
    detail: bool = False,
) -> dict:
    """账号序列化：列表与详情共用字段；detail=True 追加 createdAt/updatedAt。"""
    permissions: list[str] = []
    for _, _, role_permissions in roles:
        for code in role_permissions or []:
            if code not in permissions:
                permissions.append(code)
    data = {
        "id": user.id,
        "username": user.username,
        "realName": user.real_name,
        "accountType": user.account_type,
        "areaId": user.area_id,
        "areaName": area_name,
        "staffId": user.staff_id,
        "staffName": staff_name,
        "dept": user.dept,
        "phone": user.phone,
        "status": user.status,
        "roles": [code for _, code, _ in roles],
        "roleIds": [role_id for role_id, _, _ in roles],
        "permissions": permissions,
        "lastLoginAt": to_local_iso(user.last_login_at),
        "mustChangePwd": bool(user.must_change_pwd),
    }
    if detail:
        data["createdAt"] = to_local_iso(user.created_at)
        data["updatedAt"] = to_local_iso(user.updated_at)
    return data


def _serialize_user_detail(db: Session, user: User) -> dict:
    """单个账号详情：实时查角色、区域名与人员姓名。"""
    roles = _role_info_map(db, [user.id]).get(user.id, [])
    area_name = db.scalar(select(Area.name).where(Area.id == user.area_id)) if user.area_id is not None else None
    staff_name = db.scalar(select(Staff.name).where(Staff.id == user.staff_id)) if user.staff_id is not None else None
    return _serialize_user(user, roles, area_name=area_name, staff_name=staff_name, detail=True)


def _get_user(db: Session, user_id: int) -> User:
    """取未逻辑删除账号，不存在返回 40401。"""
    user = db.scalar(select(User).where(User.id == user_id, User.deleted_at.is_(None)))
    if user is None:
        raise AppError(40401, "资源不存在", 404)
    return user


def list_users(
    db: Session,
    *,
    keyword: str | None = None,
    role: str | None = None,
    status: int | None = None,
    account_type: str | None = None,
    page: int = 1,
    size: int = 20,
) -> dict:
    """账号列表：keyword/role/status/accountType 过滤 + 分页 + 角色/权限/人员/区域名称展开。"""
    size = max(1, min(size, 100))
    conditions = [User.deleted_at.is_(None)]
    if keyword and keyword.strip():
        like = f"%{keyword.strip()}%"
        conditions.append(or_(User.username.like(like), User.real_name.like(like)))
    if status is not None:
        conditions.append(User.status == status)
    if account_type:
        conditions.append(User.account_type == account_type)
    if role:
        conditions.append(
            select(UserRole.role_id)
            .join(Role, Role.id == UserRole.role_id)
            .where(UserRole.user_id == User.id, Role.code == role)
            .exists()
        )

    total = db.scalar(select(func.count()).select_from(User).where(*conditions))
    users = db.execute(
        select(User)
        .where(*conditions)
        .order_by(User.id)
        .offset((page - 1) * size)
        .limit(size)
    ).scalars().all()

    items: list[dict] = []
    if users:
        user_ids = [u.id for u in users]
        roles_map = _role_info_map(db, user_ids)

        area_ids = {u.area_id for u in users if u.area_id is not None}
        area_names: dict[int, str] = {}
        if area_ids:
            area_names = dict(db.execute(select(Area.id, Area.name).where(Area.id.in_(area_ids))).all())

        staff_ids = {u.staff_id for u in users if u.staff_id is not None}
        staff_names: dict[int, str] = {}
        if staff_ids:
            staff_names = dict(db.execute(select(Staff.id, Staff.name).where(Staff.id.in_(staff_ids))).all())

        for u in users:
            items.append(
                _serialize_user(
                    u,
                    roles_map.get(u.id, []),
                    area_name=area_names.get(u.area_id) if u.area_id is not None else None,
                    staff_name=staff_names.get(u.staff_id) if u.staff_id is not None else None,
                )
            )
    return {"items": items, "total": total or 0, "page": page, "size": size}


def get_user_detail(db: Session, user_id: int) -> dict:
    """账号详情：不存在或已逻辑删除返回 40401。"""
    return _serialize_user_detail(db, _get_user(db, user_id))


def list_roles(db: Session) -> list[dict]:
    """角色字典：按 id 升序返回角色码、名称、权限点与描述。"""
    roles = db.execute(select(Role).order_by(Role.id)).scalars().all()
    return [
        {
            "id": role.id,
            "code": role.code,
            "name": role.name,
            "permissions": role.permissions,
            "description": role.description,
        }
        for role in roles
    ]


def _clean_optional(value: str | None, *, max_len: int, label: str) -> str | None:
    """可选文本字段：去首尾空白，空转 None，超长抛 40001。"""
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    if len(text) > max_len:
        raise _bad(f"{label}最长为 {max_len} 个字符")
    return text


def _validate_real_name(value: str | None) -> str:
    text = (value or "").strip()
    if not text:
        raise _bad("姓名或岗位名不能为空")
    if len(text) > 32:
        raise _bad("姓名或岗位名最长为 32 个字符")
    return text


def _validate_username(db: Session, value: str | None) -> str:
    """用户名：非空、≤32、未占用（含已逻辑删除行，靠唯一索引占位）。"""
    text = (value or "").strip()
    if not text:
        raise _bad("用户名不能为空")
    if len(text) > 32:
        raise _bad("用户名最长为 32 个字符")
    exists_row = db.scalar(select(User.id).where(User.username == text))
    if exists_row is not None:
        raise AppError(40902, "该用户名已存在", 409)
    return text


def _validate_password(value: str | None, *, label: str) -> str:
    """密码长度 8–32 且不能全为空白。"""
    if not value or not 8 <= len(value) <= 32 or not value.strip():
        raise _bad(f"{label}长度需为 8–32 个字符")
    return value


def _resolve_role_ids(db: Session, role_ids: list[int] | None) -> list[int]:
    """角色去重保序；至少一个且全部存在。"""
    unique: list[int] = []
    for role_id in role_ids or []:
        if role_id not in unique:
            unique.append(role_id)
    if not unique:
        raise _bad("角色不能为空")
    existing = set(db.execute(select(Role.id).where(Role.id.in_(unique))).scalars().all())
    if any(role_id not in existing for role_id in unique):
        raise _bad("角色不存在")
    return unique


def _validate_account_binding(
    db: Session,
    *,
    account_type: str,
    staff_id: int | None,
    area_id: int | None,
) -> None:
    """按账号类型校验绑定互斥：个人账号必须且只能绑人员，岗位账号必须且只能指定区域。"""
    if account_type == "personal":
        if staff_id is None:
            raise _bad("个人账号必须且只能绑定人员")
        if area_id is not None:
            raise _bad("个人账号不能指定区域")
        if db.get(Staff, staff_id) is None:
            raise _bad("绑定人员不存在")
        return
    if account_type == "post":
        if area_id is None:
            raise _bad("岗位账号必须且只能指定区域")
        if staff_id is not None:
            raise _bad("岗位账号不能绑定人员")
        if db.get(Area, area_id) is None:
            raise _bad("所属区域不存在")
        return
    raise _bad("账号类型不合法")


def _assert_post_area_free(db: Session, area_id: int, *, exclude_user_id: int | None = None) -> None:
    """同区域只允许一个启用且未删除的岗位账号（停用或已删除的不占位）。"""
    query = select(User.id).where(
        User.account_type == "post",
        User.area_id == area_id,
        User.status == 1,
        User.deleted_at.is_(None),
    )
    if exclude_user_id is not None:
        query = query.where(User.id != exclude_user_id)
    if db.scalar(query.limit(1)) is not None:
        raise AppError(40904, "该区域已有岗位账号", 409)


def create_user(db: Session, operator: User, payload: UserCreateIn, ip: str | None = None) -> dict:
    """新增账号：类型决定绑定字段；岗位账号校验同区域唯一；写 user.create 日志。"""
    username = _validate_username(db, payload.username)
    real_name = _validate_real_name(payload.real_name)
    dept = _clean_optional(payload.dept, max_len=64, label="部门")
    phone = _clean_optional(payload.phone, max_len=20, label="联系电话")
    password = _validate_password(payload.password, label="初始密码")
    _validate_account_binding(
        db,
        account_type=payload.account_type,
        staff_id=payload.staff_id,
        area_id=payload.area_id,
    )
    role_ids = _resolve_role_ids(db, payload.role_ids)
    if payload.account_type == "post":
        _assert_post_area_free(db, payload.area_id)

    user = User(
        username=username,
        password_hash=hash_password(password),
        real_name=real_name,
        account_type=payload.account_type,
        area_id=payload.area_id if payload.account_type == "post" else None,
        staff_id=payload.staff_id if payload.account_type == "personal" else None,
        dept=dept,
        phone=phone,
        status=1,
        must_change_pwd=0,
        fail_count=0,
    )
    db.add(user)
    db.flush()  # 取自增 id 后再写角色关联与日志
    for role_id in role_ids:
        db.add(UserRole(user_id=user.id, role_id=role_id))
    write_account_log(
        db,
        user_id=operator.id,
        action="user.create",
        target_type="user",
        target_id=str(user.id),
        detail={"username": username, "accountType": payload.account_type, "roleIds": role_ids},
        ip=ip,
    )
    db.commit()
    db.refresh(user)
    return _serialize_user_detail(db, user)


def update_user(
    db: Session,
    operator: User,
    user_id: int,
    payload: UserUpdateIn,
    ip: str | None = None,
) -> dict:
    """修改账号资料与角色：username/accountType 不可改；启用的岗位账号改区域需校验唯一；替换角色关联。"""
    user = _get_user(db, user_id)
    real_name = _validate_real_name(payload.real_name)
    dept = _clean_optional(payload.dept, max_len=64, label="部门")
    phone = _clean_optional(payload.phone, max_len=20, label="联系电话")
    _validate_account_binding(
        db,
        account_type=user.account_type,
        staff_id=payload.staff_id,
        area_id=payload.area_id,
    )
    role_ids = _resolve_role_ids(db, payload.role_ids)
    if user.account_type == "post" and user.status == 1:
        _assert_post_area_free(db, payload.area_id, exclude_user_id=user.id)

    user.real_name = real_name
    user.dept = dept
    user.phone = phone
    if user.account_type == "personal":
        user.staff_id = payload.staff_id
        user.area_id = None
    else:
        user.area_id = payload.area_id
        user.staff_id = None

    # 角色关联全量替换：先清空再按去重后的顺序写入
    db.execute(delete(UserRole).where(UserRole.user_id == user.id))
    for role_id in role_ids:
        db.add(UserRole(user_id=user.id, role_id=role_id))
    write_account_log(
        db,
        user_id=operator.id,
        action="user.update",
        target_type="user",
        target_id=str(user.id),
        detail={"username": user.username, "realName": real_name, "roleIds": role_ids},
        ip=ip,
    )
    db.commit()
    db.refresh(user)
    return _serialize_user_detail(db, user)


def set_user_status(
    db: Session,
    operator: User,
    user_id: int,
    payload: UserStatusIn,
    ip: str | None = None,
) -> dict:
    """启用/停用账号：不可停用当前登录账号；重新启用岗位账号需校验同区域唯一。"""
    if payload.status not in (0, 1):
        raise _bad("账号状态只能为 0 或 1")
    user = _get_user(db, user_id)
    if payload.status == 0 and user.id == operator.id:
        raise AppError(40901, "不能停用当前登录账号", 409)
    if payload.status == 1 and user.account_type == "post" and user.area_id is not None:
        _assert_post_area_free(db, user.area_id, exclude_user_id=user.id)

    user.status = payload.status
    write_account_log(
        db,
        user_id=operator.id,
        action="user.status",
        target_type="user",
        target_id=str(user.id),
        detail={"username": user.username, "status": payload.status},
        ip=ip,
    )
    db.commit()
    db.refresh(user)
    return _serialize_user_detail(db, user)


def reset_user_password(
    db: Session,
    operator: User,
    user_id: int,
    payload: ResetPasswordIn | None,
    ip: str | None = None,
) -> dict:
    """重置密码：默认 Campus@123；置 must_change_pwd=1 并清零失败次数/锁定；日志不含密码。"""
    user = _get_user(db, user_id)
    if payload is not None and payload.password is not None:
        password = _validate_password(payload.password, label="新密码")
    else:
        password = DEFAULT_RESET_PASSWORD
    user.password_hash = hash_password(password)
    user.must_change_pwd = 1
    user.fail_count = 0
    user.locked_until = None
    write_account_log(
        db,
        user_id=operator.id,
        action="user.reset_password",
        target_type="user",
        target_id=str(user.id),
        detail={"username": user.username, "mustChangePwd": True},
        ip=ip,
    )
    db.commit()
    return {"userId": user.id, "username": user.username, "password": password, "mustChangePwd": True}


def delete_user(db: Session, operator: User, user_id: int, ip: str | None = None) -> None:
    """逻辑删除账号：不可删除当前账号；被复核/任务/进度/反馈任一引用时拒绝并提示改为停用。"""
    user = _get_user(db, user_id)
    if user.id == operator.id:
        raise AppError(40901, "不能删除当前登录账号", 409)

    has_review = db.scalar(select(exists().where(EventReview.reviewer_id == user.id)))
    has_task = db.scalar(
        select(
            exists().where(
                or_(DisposalTask.assigner_id == user.id, DisposalTask.assignee_id == user.id)
            )
        )
    )
    has_progress = db.scalar(select(exists().where(TaskProgress.operator_id == user.id)))
    has_feedback = db.scalar(select(exists().where(DisposalFeedback.submitter_id == user.id)))
    if has_review or has_task or has_progress or has_feedback:
        raise AppError(40901, "该账号存在关联记录，无法删除，可改为停用", 409)

    user.deleted_at = datetime.now()
    user.status = 0
    write_account_log(
        db,
        user_id=operator.id,
        action="user.delete",
        target_type="user",
        target_id=str(user.id),
        detail={"username": user.username},
        ip=ip,
    )
    db.commit()
