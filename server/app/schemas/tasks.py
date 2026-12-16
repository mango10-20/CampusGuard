"""任务相关出入参：对外 JSON 用 camelCase（alias_generator）。"""

from typing import Literal

from pydantic import field_validator

from app.schemas.events import CamelModel


class CreateTaskIn(CamelModel):
    """人工指派（POST /tasks）：事件待派发时由管理员指定承接账号。"""

    event_id: int
    assignee_id: int
    staff_id: int | None = None


class AcceptIn(CamelModel):
    """接单（POST /tasks/{id}/accept）：岗位账号必填 staffId，个人账号忽略。"""

    staff_id: int | None = None


class ProgressIn(CamelModel):
    """追加进度（POST /tasks/{id}/progress）：content 去首尾空白后 1–500 字。"""

    content: str

    @field_validator("content")
    @classmethod
    def check_content(cls, value: str) -> str:
        text = (value or "").strip()
        if not text or len(text) > 500:
            raise ValueError("进度内容长度需为 1–500 个字符")
        return text


class FeedbackIn(CamelModel):
    """提交处置反馈（POST /tasks/{id}/feedback）。"""

    staff_id: int | None = None
    content: str
    result: str | None = None
    media_paths: list[str] | None = None

    @field_validator("content")
    @classmethod
    def check_content(cls, value: str) -> str:
        text = (value or "").strip()
        if not text or len(text) > 2000:
            raise ValueError("现场情况说明长度需为 1–2000 个字符")
        return text

    @field_validator("result")
    @classmethod
    def check_result(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        if not text:
            return None
        if len(text) > 64:
            raise ValueError("处置结果最多 64 个字符")
        return text

    @field_validator("media_paths")
    @classmethod
    def check_media_paths(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        if len(value) > 9:
            raise ValueError("附件最多 9 个")
        for path in value:
            if not isinstance(path, str) or not path.strip():
                raise ValueError("附件路径不能为空")
            if len(path) > 255:
                raise ValueError("附件路径最多 255 个字符")
        return value


class CancelIn(CamelModel):
    """取消任务（POST /tasks/{id}/cancel）：取消原因去空白后 1–200 字。"""

    staff_id: int | None = None
    reason: str

    @field_validator("reason")
    @classmethod
    def check_reason(cls, value: str) -> str:
        text = (value or "").strip()
        if not text or len(text) > 200:
            raise ValueError("取消原因长度需为 1–200 个字符")
        return text


class RecheckIn(CamelModel):
    """复查（POST /tasks/{id}/recheck）：pass 通过 / return 退回（退回时 note 必填，由 service 校验）。"""

    staff_id: int | None = None
    result: Literal["pass", "return"]
    note: str | None = None

    @field_validator("note")
    @classmethod
    def check_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        if len(text) > 500:
            raise ValueError("复查意见最多 500 个字符")
        return text or None
