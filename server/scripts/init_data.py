"""初始化登录账号：admin + admin01 两个个人账号 + 6 个区域岗位账号。

用法（在 server/ 目录下）：python scripts/init_data.py
幂等：已存在的 username 直接跳过，不覆盖已修改的密码与角色。
角色、区域、人员由 docs/schema.sql 灌入，本脚本只补 user 与 user_role。
"""

import sys
from pathlib import Path

# 让脚本能从 server/ 目录导入 app 包
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.models.area import Area  # noqa: E402
from app.models.role import Role  # noqa: E402
from app.models.staff import Staff  # noqa: E402
from app.models.user import User  # noqa: E402
from app.models.user_role import UserRole  # noqa: E402

ADMIN_PASSWORD = "Admin@123"
POST_PASSWORD = "Post@123"

# 区域 id -> 岗位账号登录名（docs/04 §2、schema.sql 头部注释）
POST_ACCOUNTS: dict[int, str] = {
    1: "post-teach",
    2: "post-lab",
    3: "post-dorm",
    4: "post-lib",
    5: "post-fire",
    6: "post-gate",
}


def ensure_accounts(session: Session) -> tuple[list[str], list[str]]:
    """创建缺失账号，返回 (新增列表, 跳过列表)。"""
    role_ids: dict[str, int] = {
        code: role_id for code, role_id in session.execute(select(Role.code, Role.id)).all()
    }
    if "admin" not in role_ids or "guard" not in role_ids:
        raise SystemExit("缺少角色 admin/guard，请先执行 docs/schema.sql")

    areas: dict[int, Area] = {
        area.id: area for area in session.execute(select(Area).order_by(Area.id)).scalars().all()
    }
    if not areas:
        raise SystemExit("area 表为空，请先执行 docs/schema.sql")
    if session.get(Staff, 1) is None:
        raise SystemExit("staff 表缺少 id=1（admin 绑定的自然人），请先执行 docs/schema.sql")

    # 账号清单：admin 绑 staff_id=1（与 docs/04 §2 示例一致），岗位账号不绑人
    definitions: list[dict] = [
        {
            "username": "admin",
            "password": ADMIN_PASSWORD,
            "real_name": "张伟",
            "account_type": "personal",
            "area_id": None,
            "staff_id": 1,
            "dept": "保卫处 · 信息科",
            "role_code": "admin",
        },
        # 第二个个人管理员账号（与 admin 均绑定 staff_id=1 张伟，见 docs/04 §3 示例）
        {
            "username": "admin01",
            "password": ADMIN_PASSWORD,
            "real_name": "张伟",
            "account_type": "personal",
            "area_id": None,
            "staff_id": 1,
            "dept": "保卫处 · 信息科",
            "role_code": "admin",
        },
    ]
    for area_id, username in POST_ACCOUNTS.items():
        area = areas.get(area_id)
        if area is None:
            raise SystemExit(f"缺少区域 id={area_id}，请先执行 docs/schema.sql")
        definitions.append(
            {
                "username": username,
                "password": POST_PASSWORD,
                "real_name": f"{area.name}保安亭",
                "account_type": "post",
                "area_id": area_id,
                "staff_id": None,
                "dept": "保卫处 · 安保一队",
                "role_code": "guard",
            }
        )

    existing: set[str] = set(session.execute(select(User.username)).scalars().all())
    created: list[str] = []
    skipped: list[str] = []
    for item in definitions:
        if item["username"] in existing:
            skipped.append(item["username"])
            continue
        user = User(
            username=item["username"],
            password_hash=hash_password(item["password"]),
            real_name=item["real_name"],
            account_type=item["account_type"],
            area_id=item["area_id"],
            staff_id=item["staff_id"],
            dept=item["dept"],
            status=1,
            must_change_pwd=0,
        )
        session.add(user)
        session.flush()  # 取到自增 id 后再写关联表
        session.add(UserRole(user_id=user.id, role_id=role_ids[item["role_code"]]))
        created.append(item["username"])
    session.commit()
    return created, skipped


def main() -> None:
    with SessionLocal() as session:
        created, skipped = ensure_accounts(session)
    print(f"新增账号 {len(created)} 个：{', '.join(created) or '-'}")
    print(f"已存在跳过 {len(skipped)} 个：{', '.join(skipped) or '-'}")


if __name__ == "__main__":
    main()
