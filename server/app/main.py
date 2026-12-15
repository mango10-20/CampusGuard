"""业务后端入口：FastAPI 应用工厂。"""

import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.core.config import SERVER_DIR
from app.core.exceptions import register_exception_handlers
from app.routers import areas as areas_router
from app.routers import auth as auth_router
from app.routers import cameras as cameras_router
from app.routers import events as events_router
from app.routers import logs as logs_router
from app.routers import rules as rules_router
from app.routers import staff as staff_router
from app.routers import statistics as statistics_router
from app.routers import tasks as tasks_router
from app.routers import users as users_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

# 静态证据资源根目录（docs/04 §10）：仓库根 static/ 挂到 /static，不鉴权
STATIC_DIR = SERVER_DIR.parent / "static"


def create_app() -> FastAPI:
    app = FastAPI(title="CampusGuard API", version="0.1.0")
    # 统一响应与异常（docs/04 §1.1、§1.2）
    register_exception_handlers(app)
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    # 全部业务路由挂在 /api/v1 下
    app.include_router(auth_router.router, prefix="/api/v1")
    app.include_router(events_router.router, prefix="/api/v1")
    app.include_router(staff_router.router, prefix="/api/v1")
    app.include_router(tasks_router.router, prefix="/api/v1")
    app.include_router(users_router.router, prefix="/api/v1")
    app.include_router(statistics_router.router, prefix="/api/v1")
    app.include_router(logs_router.router, prefix="/api/v1")
    app.include_router(areas_router.router, prefix="/api/v1")
    app.include_router(cameras_router.router, prefix="/api/v1")
    app.include_router(rules_router.router, prefix="/api/v1")
    return app


app = create_app()
