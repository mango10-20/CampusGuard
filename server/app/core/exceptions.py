"""业务异常与全局异常处理器：保证任何错误都返回 {code, message, data}，不向客户端吐堆栈。"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.responses import fail

logger = logging.getLogger("campusguard")


class AppError(Exception):
    """业务层抛出的可预期错误，携带 docs/04 错误码与对应 HTTP 状态码。"""

    def __init__(self, code: int, message: str, http_status: int, data=None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.data = data


def register_exception_handlers(app: FastAPI) -> None:
    """把四类异常统一收口到 {code, message, data}。"""

    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        if exc.http_status >= 500:
            logger.error("业务异常 %s: %s %s", exc.code, request.method, request.url.path)
        return fail(exc.code, exc.message, exc.http_status, exc.data)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        # 40001：把出错字段名拼进 message，方便前端定位
        details: list[str] = []
        for err in exc.errors():
            location = [str(part) for part in err.get("loc", ()) if part not in ("body", "query", "path")]
            field = ".".join(location) or "请求体"
            details.append(f"{field}: {err.get('msg', '参数不合法')}")
        return fail(40001, "参数校验失败：" + "；".join(details), 400, None)

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 404:
            return fail(40401, "资源不存在", 404, None)
        if exc.status_code == 405:
            return fail(40001, "请求方法不允许", 405, None)
        return fail(40001, str(exc.detail), exc.status_code, None)

    @app.exception_handler(Exception)
    async def unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
        # 50001：堆栈只进服务端日志，客户端只看到固定文案
        logger.exception("未处理异常: %s %s", request.method, request.url.path)
        return fail(50001, "服务器内部错误", 500, None)
