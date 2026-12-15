"""统计路由（/api/v1/statistics*）：查询权限 stat:view，导出权限 stat:export。"""

from datetime import date

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_permissions
from app.core.responses import ok
from app.models.user import User
from app.services import statistics as statistics_service

router = APIRouter(tags=["statistics"])


@router.get("/statistics/overview")
def get_overview(
    start_date: date | None = Query(default=None, alias="startDate"),
    end_date: date | None = Query(default=None, alias="endDate"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("stat:view")),
):
    """统计总览：事件总数、复核有效率、闭环率、平均处置时长。"""
    return ok(statistics_service.overview(db, start_date, end_date))


@router.get("/statistics/trend")
def get_trend(
    start_date: date | None = Query(default=None, alias="startDate"),
    end_date: date | None = Query(default=None, alias="endDate"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("stat:view")),
):
    """按日趋势：默认最近 7 天，缺失日期补 0。"""
    return ok(statistics_service.trend(db, start_date, end_date))


@router.get("/statistics/by-type")
def get_by_type(
    start_date: date | None = Query(default=None, alias="startDate"),
    end_date: date | None = Query(default=None, alias="endDate"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("stat:view")),
):
    """按事件类型分布。"""
    return ok(statistics_service.by_type(db, start_date, end_date))


@router.get("/statistics/by-area")
def get_by_area(
    start_date: date | None = Query(default=None, alias="startDate"),
    end_date: date | None = Query(default=None, alias="endDate"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("stat:view")),
):
    """按责任区域分布。"""
    return ok(statistics_service.by_area(db, start_date, end_date))


@router.get("/statistics/export")
def export_statistics(
    fmt: str = Query(default="xlsx", alias="format"),
    start_date: date | None = Query(default=None, alias="startDate"),
    end_date: date | None = Query(default=None, alias="endDate"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("stat:export")),
):
    """导出统计报表 xlsx（文件流，不包统一 JSON 外壳）；PDF 暂不支持返回 40001。"""
    content, filename = statistics_service.export_statistics(db, start_date, end_date, fmt)
    return Response(
        content=content,
        media_type=statistics_service.XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )
