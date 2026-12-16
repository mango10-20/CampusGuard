"""账号与人员管理出入参（docs/04 §3）：对外 JSON 用 camelCase，校验细则在 services 层给出中文提示。"""

from app.schemas.events import CamelModel


class UserCreateIn(CamelModel):
    """新增账号（POST /users）：字段必填与互斥由 accountType 决定，在 services/users.py 校验。"""

    username: str = ""
    real_name: str = ""
    account_type: str = ""
    staff_id: int | None = None
    area_id: int | None = None
    dept: str | None = None
    phone: str | None = None
    role_ids: list[int] = []
    password: str | None = None


class UserUpdateIn(CamelModel):
    """修改账号资料与角色（PUT /users/{id}）：不接收 username/accountType（传入忽略）。"""

    real_name: str = ""
    dept: str | None = None
    phone: str | None = None
    staff_id: int | None = None
    area_id: int | None = None
    role_ids: list[int] = []


class UserStatusIn(CamelModel):
    """启用/停用账号（PATCH /users/{id}/status）：status 只能为 0 或 1。"""

    status: int = -1


class ResetPasswordIn(CamelModel):
    """重置密码（POST /users/{id}/reset-password）：password 省略或 null 时用默认初始密码。"""

    password: str | None = None


class StaffIn(CamelModel):
    """人员新增/修改（POST/PUT /staff）：姓名必填、电话与区域可空。"""

    name: str = ""
    phone: str | None = None
    area_id: int | None = None


class StaffStatusIn(CamelModel):
    """人员在职/离职（PATCH /staff/{id}/status）：enabled 只能为 0 或 1。"""

    enabled: int = -1
