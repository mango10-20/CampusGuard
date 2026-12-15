"""统计报表业务规则：总览指标、按日趋势、类型与区域分布、xlsx 导出（docs/04 §7、docs/05 §6）。"""

from datetime import date, datetime, time, timedelta
from io import BytesIO

from openpyxl import Workbook
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.models.area import Area
from app.models.camera import Camera
from app.models.disposal_task import DisposalTask
from app.models.event import Event
from app.models.event_review import EventReview
from app.services.events import EVENT_LABELS

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def resolve_datetime_range(
    start_date: date | None, end_date: date | None
) -> tuple[datetime | None, datetime | None]:
    """本地日期区间转半开 DATETIME 区间 [start 00:00, end+1d 00:00)；反向区间返回 40001。"""
    if start_date is not None and end_date is not None and start_date > end_date:
        raise AppError(40001, "参数校验失败：startDate 不能晚于 endDate", 400)
    start_dt = datetime.combine(start_date, time.min) if start_date is not None else None
    end_excl = datetime.combine(end_date + timedelta(days=1), time.min) if end_date is not None else None
    return start_dt, end_excl


def _event_time_conditions(start_dt: datetime | None, end_excl: datetime | None) -> list:
    conditions = []
    if start_dt is not None:
        conditions.append(Event.start_time >= start_dt)
    if end_excl is not None:
        conditions.append(Event.start_time < end_excl)
    return conditions


def _initial_review_exists(result: str | None = None):
    conditions = [EventReview.event_id == Event.id, EventReview.review_type == "initial"]
    if result is not None:
        conditions.append(EventReview.result == result)
    return select(EventReview.id).where(*conditions).exists()


def overview(db: Session, start_date: date | None = None, end_date: date | None = None) -> dict:
    """总览四项指标及支撑计数（按事件 start_time 落入区间）。"""
    start_dt, end_excl = resolve_datetime_range(start_date, end_date)
    conditions = _event_time_conditions(start_dt, end_excl)

    total_events = db.scalar(select(func.count()).select_from(Event).where(*conditions)) or 0
    reviewed_events = db.scalar(
        select(func.count()).select_from(Event).where(*conditions, _initial_review_exists())
    ) or 0
    valid_events = db.scalar(
        select(func.count()).select_from(Event).where(*conditions, _initial_review_exists("valid"))
    ) or 0
    archived_events = db.scalar(
        select(func.count()).select_from(Event).where(*conditions, Event.status == "archived")
    ) or 0

    done_rows = db.execute(
        select(DisposalTask.created_at, DisposalTask.finished_at)
        .join(Event, Event.id == DisposalTask.event_id)
        .where(*conditions, DisposalTask.status == "done")
    ).all()
    durations: list[float] = []
    for created_at, finished_at in done_rows:
        if created_at is not None and finished_at is not None:
            durations.append((finished_at - created_at).total_seconds() / 60)

    review_valid_rate = round(valid_events / reviewed_events, 4) if reviewed_events else None
    closed_rate = round(archived_events / valid_events, 4) if valid_events else None
    avg_minutes = round(sum(durations) / len(durations), 1) if durations else None
    return {
        "totalEvents": total_events,
        "reviewedEvents": reviewed_events,
        "validEvents": valid_events,
        "archivedEvents": archived_events,
        "reviewValidRate": review_valid_rate,
        "closedRate": closed_rate,
        "avgDisposalMinutes": avg_minutes,
        "doneTaskCount": len(done_rows),
    }


def _resolve_trend_range(start_date: date | None, end_date: date | None) -> tuple[date, date]:
    """趋势区间：都未传默认最近 7 天（含今天）；只传一端时另一端按默认补齐。"""
    today = date.today()
    if start_date is None and end_date is None:
        end = today
        start = end - timedelta(days=6)
    elif end_date is None:
        end = today
        start = start_date
    elif start_date is None:
        end = end_date
        start = end - timedelta(days=6)
    else:
        start, end = start_date, end_date

    if start > end:
        raise AppError(40001, "参数校验失败：startDate 不能晚于 endDate", 400)
    if (end - start).days + 1 > 366:
        raise AppError(40001, "参数校验失败：日期范围不能超过 366 天", 400)
    return start, end


def trend(db: Session, start_date: date | None = None, end_date: date | None = None) -> dict:
    """按日趋势：区间逐日给出事件总数、复核有效数、已归档数，缺失日期补 0。"""
    start, end = _resolve_trend_range(start_date, end_date)
    start_dt = datetime.combine(start, time.min)
    end_excl = datetime.combine(end + timedelta(days=1), time.min)
    conditions = [Event.start_time >= start_dt, Event.start_time < end_excl]
    day_col = func.date(Event.start_time)

    def _per_day(extra_conditions: list) -> dict[str, int]:
        rows = db.execute(
            select(day_col, func.count())
            .select_from(Event)
            .where(*conditions, *extra_conditions)
            .group_by(day_col)
        ).all()
        result: dict[str, int] = {}
        for day_value, count in rows:
            key = day_value.isoformat() if hasattr(day_value, "isoformat") else str(day_value)
            result[key] = int(count)
        return result

    total_map = _per_day([])
    valid_map = _per_day([_initial_review_exists("valid")])
    archived_map = _per_day([Event.status == "archived"])

    items: list[dict] = []
    current = start
    while current <= end:
        key = current.isoformat()
        items.append(
            {
                "date": key,
                "total": total_map.get(key, 0),
                "valid": valid_map.get(key, 0),
                "archived": archived_map.get(key, 0),
            }
        )
        current += timedelta(days=1)
    return {"startDate": start.isoformat(), "endDate": end.isoformat(), "items": items}


def by_type(db: Session, start_date: date | None = None, end_date: date | None = None) -> dict:
    """按事件类型分布：仅含 count>0，按数量倒序、类型码升序。"""
    start_dt, end_excl = resolve_datetime_range(start_date, end_date)
    conditions = _event_time_conditions(start_dt, end_excl)
    total_events = db.scalar(select(func.count()).select_from(Event).where(*conditions)) or 0
    rows = db.execute(
        select(Event.event_type, func.count())
        .select_from(Event)
        .where(*conditions)
        .group_by(Event.event_type)
    ).all()
    items = [
        {
            "eventType": event_type,
            "eventLabel": EVENT_LABELS.get(event_type, event_type),
            "count": int(count),
            "ratio": round(int(count) / total_events, 4) if total_events else 0,
        }
        for event_type, count in rows
        if count
    ]
    items.sort(key=lambda item: (-item["count"], item["eventType"]))
    return {"totalEvents": total_events, "items": items}


def by_area(db: Session, start_date: date | None = None, end_date: date | None = None) -> dict:
    """按责任区域分布：未归属区域（摄像头无 area_id/区域缺失）归并到最后。"""
    start_dt, end_excl = resolve_datetime_range(start_date, end_date)
    conditions = _event_time_conditions(start_dt, end_excl)
    total_events = db.scalar(select(func.count()).select_from(Event).where(*conditions)) or 0
    rows = db.execute(
        select(Camera.area_id, Area.name, func.count())
        .select_from(Event)
        .join(Camera, Camera.id == Event.camera_id)
        .outerjoin(Area, Area.id == Camera.area_id)
        .where(*conditions)
        .group_by(Camera.area_id, Area.name)
    ).all()

    # 同一区域可能有摄像头区域 id 相同但名称一致；按 area_id 汇总，区域缺失归到 None
    counts: dict[int | None, int] = {}
    names: dict[int | None, str] = {}
    for area_id, area_name, count in rows:
        key = area_id if (area_id is not None and area_name) else None
        counts[key] = counts.get(key, 0) + int(count)
        if key is not None:
            names[key] = area_name
        else:
            names[key] = "未归属区域"

    items = [
        {
            "areaId": key,
            "areaName": names.get(key, "未归属区域" if key is None else f"区域 #{key}"),
            "count": count,
            "ratio": round(count / total_events, 4) if total_events else 0,
        }
        for key, count in counts.items()
        if count
    ]
    items.sort(key=lambda item: (-item["count"], item["areaId"] is None, item["areaId"] or 0))
    return {"totalEvents": total_events, "items": items}


def _format_rate(rate: float | None) -> str:
    if rate is None:
        return "-"
    return f"{rate * 100:.1f}%"


def _format_avg_minutes(value: float | None) -> float | str:
    if value is None:
        return "-"
    return value


def export_statistics(
    db: Session,
    start_date: date | None = None,
    end_date: date | None = None,
    fmt: str = "xlsx",
) -> tuple[bytes, str]:
    """导出统计报表 xlsx（四张工作表）；仅支持 xlsx，PDF 返回 40001。"""
    if fmt != "xlsx":
        if fmt == "pdf":
            raise AppError(40001, "参数校验失败：PDF 导出暂未支持，请使用 xlsx", 400)
        raise AppError(40001, "参数校验失败：format 仅支持 xlsx", 400)

    # 先校验日期区间（反向/非法日期抛 40001）
    resolve_datetime_range(start_date, end_date)

    overview_data = overview(db, start_date, end_date)
    trend_data = trend(db, start_date, end_date)
    type_data = by_type(db, start_date, end_date)
    area_data = by_area(db, start_date, end_date)

    if start_date is None and end_date is None:
        range_text = "全部"
    elif start_date is not None and end_date is not None:
        range_text = f"{start_date.isoformat()} ~ {end_date.isoformat()}"
    elif start_date is not None:
        range_text = f"{start_date.isoformat()} ~ {date.today().isoformat()}"
    else:
        range_text = f"{end_date.isoformat()}"

    wb = Workbook()
    ws = wb.active
    ws.title = "总览"
    ws.append(["指标", "数值"])
    ws.append(["统计区间", range_text])
    ws.append(["事件总数", overview_data["totalEvents"]])
    ws.append(["已复核事件数", overview_data["reviewedEvents"]])
    ws.append(["复核有效事件数", overview_data["validEvents"]])
    ws.append(["已归档事件数", overview_data["archivedEvents"]])
    ws.append(["复核有效率", _format_rate(overview_data["reviewValidRate"])])
    ws.append(["闭环率", _format_rate(overview_data["closedRate"])])
    ws.append(["已完成任务数", overview_data["doneTaskCount"]])
    ws.append(["平均处置时长（分钟）", _format_avg_minutes(overview_data["avgDisposalMinutes"])])

    ws_trend = wb.create_sheet("按日趋势")
    ws_trend.append(["日期", "事件总数", "复核有效", "已归档"])
    for item in trend_data["items"]:
        ws_trend.append([item["date"], item["total"], item["valid"], item["archived"]])

    ws_type = wb.create_sheet("按类型分布")
    ws_type.append(["事件类型", "事件类型码", "事件数", "占比"])
    for item in type_data["items"]:
        ws_type.append([item["eventLabel"], item["eventType"], item["count"], f"{item['ratio'] * 100:.1f}%"])

    ws_area = wb.create_sheet("按区域分布")
    ws_area.append(["责任区域", "区域ID", "事件数", "占比"])
    for item in area_data["items"]:
        area_id = item["areaId"] if item["areaId"] is not None else "-"
        ws_area.append([item["areaName"], area_id, item["count"], f"{item['ratio'] * 100:.1f}%"])

    buffer = BytesIO()
    wb.save(buffer)
    if start_date is None and end_date is None:
        filename = "statistics_all.xlsx"
    else:
        start_str = start_date.strftime("%Y%m%d") if start_date is not None else "all"
        end_str = end_date.strftime("%Y%m%d") if end_date is not None else "all"
        filename = f"statistics_{start_str}_{end_str}.xlsx"
    return buffer.getvalue(), filename
