"""统一响应包裹：docs/04 §1.1 约定 {code, message, data}。"""

from typing import Any

from fastapi.responses import JSONResponse
from pydantic import BaseModel


def _dump(value: Any) -> Any:
    """把 Pydantic 模型按 camelCase（by_alias）转为可 JSON 序列化的数据。"""
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json", by_alias=True)
    if isinstance(value, (list, tuple)):
        return [_dump(item) for item in value]
    if isinstance(value, dict):
        return {key: _dump(item) for key, item in value.items()}
    return value


def ok(data: Any = None) -> JSONResponse:
    """成功响应：HTTP 200，code=0，message="ok"。"""
    return JSONResponse(status_code=200, content={"code": 0, "message": "ok", "data": _dump(data)})


def fail(code: int, message: str, http_status: int, data: Any = None) -> JSONResponse:
    """失败响应：HTTP 状态码与业务 code 同时表达语义（docs/04 §1.2）。"""
    return JSONResponse(status_code=http_status, content={"code": code, "message": message, "data": _dump(data)})
