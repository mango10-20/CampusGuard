"""事件相关出入参：对外 JSON 用 camelCase（alias_generator）。"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class ReviewIn(CamelModel):
    """人工复核请求体（docs/04 §5）：result 必填 valid/invalid，staffId 岗位账号必填，note 最多 500 字。"""

    result: Literal["valid", "invalid"]
    staff_id: int | None = None
    note: str | None = Field(default=None, max_length=500)
