"""只读账号列表（docs/04 §3）：供人工指派等场景选择承接账号，不含账号增删改。"""

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.deps import get_user_permissions
from app.models.area import Area
from app.models.role import Role
from app.models.user import User
from app.models.user_role import UserRole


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
    """账号列表：keyword/role/status/accountType 过滤 + 分页 + roles/permissions 展开。"""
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
        role_rows = db.execute(
            select(UserRole.user_id, Role.code)
            .join(Role, Role.id == UserRole.role_id)
            .where(UserRole.user_id.in_(user_ids))
            .order_by(Role.id)
        ).all()
        roles_map: dict[int, list[str]] = {}
        for user_id, code in role_rows:
            roles_map.setdefault(user_id, []).append(code)

        area_ids = {u.area_id for u in users if u.area_id is not None}
        area_names: dict[int, str] = {}
        if area_ids:
            area_names = dict(
                db.execute(select(Area.id, Area.name).where(Area.id.in_(area_ids))).all()
            )

        for u in users:
            items.append(
                {
                    "id": u.id,
                    "username": u.username,
                    "realName": u.real_name,
                    "accountType": u.account_type,
                    "areaId": u.area_id,
                    "areaName": area_names.get(u.area_id) if u.area_id is not None else None,
                    "staffId": u.staff_id,
                    "dept": u.dept,
                    "status": u.status,
                    "roles": roles_map.get(u.id, []),
                    "permissions": get_user_permissions(db, u.id),
                }
            )
    return {"items": items, "total": total or 0, "page": page, "size": size}
