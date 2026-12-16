"""事件查询、详情、时间线与人工复核业务规则（docs/04 §5、docs/05 §1）。"""

from datetime import datetime, timedelta

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.models.area import Area
from app.models.camera import Camera
from app.models.detection_region import DetectionRegion
from app.models.disposal_feedback import DisposalFeedback
from app.models.disposal_task import DisposalTask
from app.models.event import Event
from app.models.event_media import EventMedia
from app.models.event_review import EventReview
from app.models.staff import Staff
from app.models.system_log import SystemLog
from app.models.task_progress import TaskProgress
from app.models.user import User
from app.schemas.events import ReviewIn
from app.services import realtime as realtime_service

EVENT_LABELS = {
    "fire": "明火",
    "smoke": "烟雾",
    "fall": "跌倒",
    "intrusion": "禁区入侵",
    "illegal_park": "违停",
    "fire_lane": "通道占用",
}

STATUS_LABELS = {
    "pending": "待复核",
    "pending_dispatch": "待派发",
    "pending_accept": "待接收",
    "processing": "处理中",
    "pending_recheck": "待复查",
    "archived": "已归档",
    "false_alarm": "误报归档",
}

# 复核未完成任务判定（docs/05 §1.5）：同一事件同时最多一个未完成任务
UNFINISHED_TASK_STATUSES = ("pending_accept", "processing", "pending_recheck")

# 派发任务内容模板（docs/05 §1.8：按事件类型套模板）
TASK_CONTENT_TEMPLATES = {
    "fire": "请到现场确认是否存在明火或设备异常，注意通风，必要时报警并疏散人员。",
    "smoke": "请到现场确认烟雾来源，排查是否存在明火或设备异常，注意通风。",
    "fall": "请到现场确认人员状况，必要时联系校医或拨打急救电话，并设置警示。",
    "intrusion": "请到现场核实进入禁区人员身份，劝离并检查门禁或围挡是否完好。",
    "illegal_park": "请到现场核实车辆停放情况，劝离或记录车牌并通知车主移车。",
    "fire_lane": "请到现场确认消防通道占用情况，通知移车或清理障碍物，保持通道畅通。",
}

# 事件等级 -> 派发截止时间（分钟）：高 30 分钟、中 2 小时、低 4 小时
DEADLINE_MINUTES = {"high": 30, "mid": 120, "low": 240}


def to_local_naive(value: datetime | None) -> datetime | None:
    """带时区的入参转本地 naive 时间，与 DATETIME 列口径一致。"""
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone().replace(tzinfo=None)
    return value


def to_local_iso(value: datetime | None) -> str | None:
    """数据库 naive 本地时间 -> 带时区 ISO 8601（如 +08:00）。"""
    if value is None:
        return None
    return value.astimezone().isoformat(timespec="seconds")


def _event_base_fields(event: Event, camera: Camera, region_name: str | None, reviewer: str | None) -> dict:
    return {
        "id": event.id,
        "eventNo": event.event_no,
        "cameraId": event.camera_id,
        "cameraName": camera.name if camera else None,
        "regionId": event.region_id,
        "regionName": region_name,
        "eventType": event.event_type,
        "eventLabel": EVENT_LABELS.get(event.event_type, event.event_type),
        "eventLevel": event.event_level,
        "startTime": to_local_iso(event.start_time),
        "endTime": to_local_iso(event.end_time),
        "durationSec": event.duration_sec,
        "confidence": float(event.confidence) if event.confidence is not None else None,
        "status": event.status,
        "statusLabel": STATUS_LABELS.get(event.status, event.status),
        "snapshotUrl": f"/static/{event.snapshot_path}" if event.snapshot_path else None,
        "reviewer": reviewer,
        "createdAt": to_local_iso(event.created_at),
    }


def _assert_area_scope(camera: Camera | None, user: User) -> None:
    """岗位账号只能访问本区域事件（docs/05 §1.6 区域即权限边界）。"""
    if user.account_type != "post":
        return
    if camera is None or camera.area_id is None or camera.area_id != user.area_id:
        raise AppError(40301, "无该操作权限", 403)


def _latest_reviewers(db: Session, event_ids: list[int]) -> dict[int, str]:
    """取每个事件最近一条复核/复查记录的操作人姓名（优先自然人姓名，空则账号姓名）。"""
    if not event_ids:
        return {}
    rows = db.execute(
        select(EventReview.event_id, EventReview.reviewed_at, EventReview.id, Staff.name, User.real_name)
        .select_from(EventReview)
        .outerjoin(Staff, Staff.id == EventReview.staff_id)
        .outerjoin(User, User.id == EventReview.reviewer_id)
        .where(EventReview.event_id.in_(event_ids))
        .order_by(EventReview.event_id, EventReview.reviewed_at.desc(), EventReview.id.desc())
    ).all()
    result: dict[int, str] = {}
    for event_id, _reviewed_at, _rid, staff_name, real_name in rows:
        if event_id not in result:
            result[event_id] = staff_name or real_name or ""
    return result


TERMINAL_EVENT_STATUSES = ("archived", "false_alarm")


def _latest_review_notes(db: Session, event_ids: list[int]) -> dict[int, str | None]:
    """每个事件最近一条复核/复查记录的备注（去空白）；空备注保留 None 以便回退状态名。"""
    if not event_ids:
        return {}
    rows = db.execute(
        select(EventReview.event_id, EventReview.note, EventReview.reviewed_at, EventReview.id)
        .where(EventReview.event_id.in_(event_ids))
        .order_by(EventReview.event_id, EventReview.reviewed_at.desc(), EventReview.id.desc())
    ).all()
    notes: dict[int, str | None] = {}
    for event_id, note, _reviewed_at, _rid in rows:
        if event_id in notes:
            continue
        notes[event_id] = (note or "").strip() or None
    return notes


def _history_log_detail(
    *,
    total: int,
    page: int,
    size: int,
    status: str | None,
    event_type: str | None,
    level: str | None,
    camera_id: int | None,
    start_time: datetime | None,
    end_time: datetime | None,
    keyword: str | None,
) -> dict:
    """历史查询日志 detail：只记非空筛选条件与结果分页信息。"""
    detail: dict = {"total": total, "page": page, "size": size}
    if status:
        detail["status"] = status
    if event_type:
        detail["eventType"] = event_type
    if level:
        detail["level"] = level
    if camera_id is not None:
        detail["cameraId"] = camera_id
    if start_time is not None:
        detail["startTime"] = to_local_naive(start_time).isoformat(timespec="seconds")
    if end_time is not None:
        detail["endTime"] = to_local_naive(end_time).isoformat(timespec="seconds")
    if keyword and keyword.strip():
        detail["keyword"] = keyword.strip()
    return detail


def _write_history_query_log(db: Session, user: User, ip: str | None, detail: dict) -> None:
    """成功执行终态历史查询后写操作日志（失败分支不会走到这里）。"""
    db.add(
        SystemLog(
            user_id=user.id,
            module="event",
            action="event.history_query",
            target_type="event_query",
            target_id=None,
            detail=detail,
            ip=ip,
            success=1,
        )
    )
    db.commit()


def list_events(
    db: Session,
    user: User,
    *,
    status: str | None = None,
    event_type: str | None = None,
    level: str | None = None,
    camera_id: int | None = None,
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    keyword: str | None = None,
    terminal: bool = False,
    page: int = 1,
    size: int = 20,
    ip: str | None = None,
) -> dict:
    """事件列表：多条件筛选 + 分页（size 上限 100）+ 岗位账号区域过滤。

    terminal=True 时仅返回终态事件（archived/false_alarm），补 disposalResult 并写历史查询日志。
    """
    size = max(1, min(size, 100))
    if terminal and status and status not in TERMINAL_EVENT_STATUSES:
        raise AppError(40001, "参数校验失败：历史查询仅支持终态事件", 400)
    conditions = []
    if status:
        conditions.append(Event.status == status)
    if terminal:
        conditions.append(Event.status.in_(TERMINAL_EVENT_STATUSES))
    if event_type:
        conditions.append(Event.event_type == event_type)
    if level:
        conditions.append(Event.event_level == level)
    if camera_id is not None:
        conditions.append(Event.camera_id == camera_id)
    if start_time is not None:
        conditions.append(Event.start_time >= to_local_naive(start_time))
    if end_time is not None:
        conditions.append(Event.start_time <= to_local_naive(end_time))
    if keyword:
        like = f"%{keyword.strip()}%"
        conditions.append(or_(Event.event_no.like(like), Camera.name.like(like)))
    if user.account_type == "post":
        if user.area_id is None:
            result = {"items": [], "total": 0, "page": page, "size": size}
            if terminal:
                _write_history_query_log(db, user, ip, _history_log_detail(total=0, page=page, size=size, status=status, event_type=event_type, level=level, camera_id=camera_id, start_time=start_time, end_time=end_time, keyword=keyword))
            return result
        conditions.append(Camera.area_id == user.area_id)

    total = db.scalar(
        select(func.count()).select_from(Event).join(Camera, Camera.id == Event.camera_id).where(*conditions)
    )
    rows = db.execute(
        select(Event, Camera)
        .join(Camera, Camera.id == Event.camera_id)
        .where(*conditions)
        .order_by(Event.start_time.desc(), Event.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    ).all()

    # 区域名一次查完
    region_ids = {event.region_id for event, _ in rows if event.region_id is not None}
    region_names: dict[int, str] = {}
    if region_ids:
        for rid, rname in db.execute(
            select(DetectionRegion.id, DetectionRegion.name).where(DetectionRegion.id.in_(region_ids))
        ).all():
            region_names[rid] = rname
    reviewers = _latest_reviewers(db, [event.id for event, _ in rows])
    disposal_notes = _latest_review_notes(db, [event.id for event, _ in rows]) if terminal else {}

    items = []
    for event, camera in rows:
        item = _event_base_fields(event, camera, region_names.get(event.region_id), reviewers.get(event.id))
        if terminal:
            item["disposalResult"] = disposal_notes.get(event.id) or STATUS_LABELS.get(event.status, event.status)
        items.append(item)
    total = total or 0
    if terminal:
        _write_history_query_log(db, user, ip, _history_log_detail(total=total, page=page, size=size, status=status, event_type=event_type, level=level, camera_id=camera_id, start_time=start_time, end_time=end_time, keyword=keyword))
    return {"items": items, "total": total, "page": page, "size": size}


def _load_event_and_camera(db: Session, event_id: int) -> tuple[Event, Camera | None]:
    row = db.execute(
        select(Event, Camera).join(Camera, Camera.id == Event.camera_id).where(Event.id == event_id)
    ).first()
    if row is None:
        raise AppError(40401, "资源不存在", 404)
    return row[0], row[1]


def get_event(db: Session, user: User, event_id: int) -> dict:
    """事件详情：基础字段 + media[] + reviews[]。"""
    event, camera = _load_event_and_camera(db, event_id)
    _assert_area_scope(camera, user)

    region_name = None
    if event.region_id is not None:
        region = db.get(DetectionRegion, event.region_id)
        region_name = region.name if region else None

    media = [
        {
            "id": m.id,
            "mediaType": m.media_type,
            "path": m.path,
            "url": f"/static/{m.path}",
            "offsetSec": m.offset_sec,
            "fileSize": m.file_size,
        }
        for m in db.execute(
            select(EventMedia).where(EventMedia.event_id == event_id).order_by(EventMedia.offset_sec, EventMedia.id)
        ).scalars().all()
    ]

    review_rows = db.execute(
        select(EventReview, Staff.name, User.real_name)
        .select_from(EventReview)
        .outerjoin(Staff, Staff.id == EventReview.staff_id)
        .outerjoin(User, User.id == EventReview.reviewer_id)
        .where(EventReview.event_id == event_id)
        .order_by(EventReview.reviewed_at.desc(), EventReview.id.desc())
    ).all()
    reviews = [
        {
            "id": er.id,
            "reviewType": er.review_type,
            "result": er.result,
            "note": er.note,
            "reviewerId": er.reviewer_id,
            "reviewerName": real_name,
            "staffId": er.staff_id,
            "staffName": staff_name,
            "reviewedAt": to_local_iso(er.reviewed_at),
        }
        for er, staff_name, real_name in review_rows
    ]

    data = _event_base_fields(event, camera, region_name, reviews[0]["staffName"] or reviews[0]["reviewerName"] if reviews else None)
    data.update(
        {
            "targetId": event.target_id,
            "ruleId": event.rule_id,
            "modelVersionId": event.model_version_id,
            "media": media,
            "reviews": reviews,
        }
    )
    return data


def get_timeline(db: Session, user: User, event_id: int) -> dict:
    """事件时间线：复核记录、处置任务、处置反馈按时间升序合并。"""
    event, camera = _load_event_and_camera(db, event_id)
    _assert_area_scope(camera, user)

    entries: list[tuple[datetime, int, dict]] = []

    review_rows = db.execute(
        select(EventReview).where(EventReview.event_id == event_id).order_by(EventReview.reviewed_at, EventReview.id)
    ).scalars().all()
    for er in review_rows:
        if er.review_type == "initial":
            title = "复核有效" if er.result == "valid" else "复核无效"
        else:
            title = "复查通过" if er.result == "pass" else "复查退回"
        entries.append(
            (
                er.reviewed_at,
                0,
                {"time": to_local_iso(er.reviewed_at), "type": "review", "title": title, "content": er.note or ""},
            )
        )

    tasks = db.execute(
        select(DisposalTask).where(DisposalTask.event_id == event_id).order_by(DisposalTask.created_at, DisposalTask.id)
    ).scalars().all()
    task_ids: list[int] = []
    for task in tasks:
        task_ids.append(task.id)
        entries.append(
            (
                task.created_at,
                1,
                {
                    "time": to_local_iso(task.created_at),
                    "type": "task",
                    "title": "生成处置任务",
                    "content": f"{task.task_no} {task.title}",
                },
            )
        )

    if task_ids:
        feedbacks = db.execute(
            select(DisposalFeedback)
            .where(DisposalFeedback.task_id.in_(task_ids))
            .order_by(DisposalFeedback.created_at, DisposalFeedback.id)
        ).scalars().all()
        for fb in feedbacks:
            entries.append(
                (
                    fb.created_at,
                    2,
                    {"time": to_local_iso(fb.created_at), "type": "feedback", "title": "提交处置反馈", "content": fb.content},
                )
            )

    entries.sort(key=lambda item: (item[0], item[1]))
    return {"items": [item[2] for item in entries]}


def resolve_staff_id(db: Session, user: User, staff_id: int | None) -> int | None:
    """操作人选人解析：岗位账号必填本区域在岗人员；个人账号取 user.staff_id（忽略入参）。"""
    if user.account_type == "post":
        if staff_id is None:
            raise AppError(40001, "参数校验失败：请选择值守人", 400)
        staff = db.get(Staff, staff_id)
        if (
            staff is None
            or staff.enabled != 1
            or user.area_id is None
            or staff.area_id != user.area_id
        ):
            raise AppError(40001, "参数校验失败：值守人不属于当前区域或已停用", 400)
        return staff.id
    return user.staff_id


def _resolve_route(db: Session, camera: Camera | None) -> tuple[str | None, Area | None, User | None]:
    """派发路由：camera.area_id → 区域启用 → 区域启用岗位账号（docs/05 §1.6 三条件）。"""
    if camera is None or camera.area_id is None:
        return "no_area", None, None
    area = db.get(Area, camera.area_id)
    if area is None or area.enabled != 1:
        return "area_disabled", None, None
    post_account = db.execute(
        select(User)
        .where(
            User.account_type == "post",
            User.area_id == area.id,
            User.status == 1,
            User.deleted_at.is_(None),
        )
        .order_by(User.id)
        .limit(1)
    ).scalar_one_or_none()
    if post_account is None:
        return "no_post_account", None, None
    return None, area, post_account


def _build_task_title(area: Area | None, camera: Camera, event_type: str) -> str:
    """{区域名} {摄像头位置} {事件类型}核查；摄像头名已以区域名开头时省略区域前缀；未归属区域时不带区域前缀（docs/05 §1.8）。"""
    label = EVENT_LABELS.get(event_type, event_type)
    if area is None or camera.name.startswith(area.name):
        return f"{camera.name} {label}核查"
    return f"{area.name} {camera.name} {label}核查"


def _next_task_no(db: Session, now: datetime) -> str:
    prefix = f"TK-{now.strftime('%Y%m%d')}-"
    last = db.scalar(select(func.max(DisposalTask.task_no)).where(DisposalTask.task_no.like(f"{prefix}%")))
    seq = int(last.split("-")[-1]) + 1 if last else 1
    return f"{prefix}{seq:04d}"


def _create_task(
    db: Session,
    event: Event,
    camera: Camera,
    area: Area,
    assignee: User,
    operator: User,
    staff_id: int | None,
    now: datetime,
) -> DisposalTask:
    """按 docs/05 §1.8 默认规则生成处置任务并写 create 流水。"""
    priority = event.event_level if event.event_level in DEADLINE_MINUTES else "mid"
    deadline = now + timedelta(minutes=DEADLINE_MINUTES[priority])
    task = DisposalTask(
        task_no=_next_task_no(db, now),
        event_id=event.id,
        assigner_id=operator.id,
        assignee_id=assignee.id,
        title=_build_task_title(area, camera, event.event_type),
        content=TASK_CONTENT_TEMPLATES.get(event.event_type, "请到现场核实情况并处置。"),
        priority=priority,
        deadline=deadline,
        status="pending_accept",
    )
    db.add(task)
    db.flush()  # 取任务自增 id
    db.add(
        TaskProgress(
            task_id=task.id,
            operator_id=operator.id,
            staff_id=staff_id,
            action="create",
            from_status=None,
            to_status="pending_accept",
            content="复核有效，系统按区域自动派发",
        )
    )
    return task


def review_event(db: Session, user: User, event_id: int, payload: ReviewIn, ip: str | None) -> dict:
    """人工复核（T1–T3）：条件更新防并发，写复核记录/任务/进度/日志。"""
    event, camera = _load_event_and_camera(db, event_id)
    _assert_area_scope(camera, user)
    staff_id = resolve_staff_id(db, user, payload.staff_id)

    if event.status != "pending":
        raise AppError(40901, "该事件已被他人复核", 409, {"status": event.status})

    now = datetime.now()
    area: Area | None = None
    post_account: User | None = None
    reason: str | None = None
    if payload.result == "invalid":
        target_status = "false_alarm"
    else:
        reason, area, post_account = _resolve_route(db, camera)
        target_status = "pending_dispatch" if reason else "pending_accept"

    # 条件更新：同一条 pending 事件并发复核时只有一个能成功（docs/05 §1.4）
    result = db.execute(
        update(Event).where(Event.id == event_id, Event.status == "pending").values(status=target_status)
    )
    if result.rowcount == 0:
        db.rollback()
        current = db.get(Event, event_id)
        raise AppError(40901, "该事件已被他人复核", 409, {"status": current.status if current else None})

    task: DisposalTask | None = None
    if target_status == "pending_accept":
        # 同一事件同时最多一个未完成任务（docs/05 §1.5）
        existing_task = db.execute(
            select(DisposalTask.id).where(
                DisposalTask.event_id == event_id, DisposalTask.status.in_(UNFINISHED_TASK_STATUSES)
            )
        ).first()
        if existing_task is not None:
            db.rollback()
            raise AppError(40901, "该事件已存在未完成任务", 409)
        task = _create_task(db, event, camera, area, post_account, user, staff_id, now)

    db.add(
        EventReview(
            event_id=event_id,
            reviewer_id=user.id,
            staff_id=staff_id,
            review_type="initial",
            result=payload.result,
            note=payload.note,
        )
    )

    detail: dict = {"fromStatus": "pending", "toStatus": target_status, "result": payload.result}
    if task is not None:
        detail["dispatch"] = {"taskNo": task.task_no, "assigneeId": post_account.id}
    if reason:
        detail["reason"] = reason
    db.add(
        SystemLog(
            user_id=user.id,
            module="event",
            action="event.review",
            target_type="event",
            target_id=str(event_id),
            detail=detail,
            ip=ip,
            success=1,
        )
    )
    db.commit()
    # 事务提交后推送实时消息（发送失败只记日志，不影响 HTTP 响应）
    realtime_service.publish_event_updated(db, event)
    if payload.result == "valid":
        if task is not None:
            realtime_service.publish_task_assigned(db, task, event)
        else:
            realtime_service.publish_task_unassigned(db, event, reason)

    if payload.result == "invalid":
        dispatch = None
    elif task is not None:
        dispatch = {
            "dispatched": True,
            "taskId": task.id,
            "taskNo": task.task_no,
            "assigneeId": post_account.id,
            "assigneeName": post_account.real_name,
            "areaName": area.name,
            "deadline": to_local_iso(task.deadline),
        }
    else:
        dispatch = {"dispatched": False, "reason": reason}

    return {"eventId": event_id, "status": target_status, "dispatch": dispatch}
