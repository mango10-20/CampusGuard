"""认证相关出入参：属性用 snake_case，对外 JSON 用 camelCase（alias_generator）。"""

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class CamelModel(BaseModel):
    """接口模型基类：序列化时字段名转 camelCase，内部仍可用 snake_case 构造。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class LoginIn(CamelModel):
    username: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=1, max_length=64)


class UserOut(CamelModel):
    id: int
    username: str
    real_name: str
    account_type: str
    area_id: int | None = None
    staff_id: int | None = None
    need_select_staff: bool
    dept: str | None = None
    roles: list[str]
    permissions: list[str]
    must_change_pwd: bool


class LoginOut(CamelModel):
    token: str
    expires_in: int
    user: UserOut


class MeOut(CamelModel):
    user: UserOut


class PasswordChangeIn(CamelModel):
    old_password: str = Field(min_length=1, max_length=72)
    new_password: str = Field(min_length=8, max_length=32)
