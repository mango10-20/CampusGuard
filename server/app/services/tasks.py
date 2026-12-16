"""处置任务查询与状态转移业务规则（docs/04 §6、docs/05 §2 任务状态机 K1–K7）。"""

import re
import uuid
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import SERVER_DIR
from app.core.deps import get_user_permissions
from app.core.exceptions import AppError
from app.models.area import Area
from app.models.camera import Camera
from app.models.disposal_feedback import DisposalFeedback
from app.models.disposal_task import DisposalTask
from app.models.event import Event
from app.models.event_review import EventReview
from app.models.staff import Staff
from app.models.system_log import SystemLog
from app.models.task_progress import TaskProgress
from app.models.user import User
from app.schemas.tasks import AcceptIn, CancelIn, CreateTaskIn, FeedbackIn, ProgressIn, RecheckIn
from app.services import realtime as realtime_service
from app.services.events import (
    DEADLINE_MINUTES,
    EVENT_LABELS,
    STATUS_LABELS,
    TASK_CONTENT_TEMPLATES,
    UNFINISHED_TASK_STATUSES,
    _build_task_title,
    _load_event_and_camera,
    _next_task_no,
    resolve_staff_id,
    to_local_iso,
)

# 任务进度流水动作中文名（docs/03 §4.2 / schema.sql 注释）
PROGRESS_ACTION_LABELS = {
    "create": "生成任务",
    "accept": "接单",
    "start": "开始处理",
    "note": "进度备注",
    "submit": "提交反馈",
    "return": "复查退回",
    "complete": "复查通过",
    "cancel": "取消任务",
}

# 任务状态中文名（docs/05 §2.1；done 在任务语境下显示"已完成"，事件对应 archived 显示"已归档"）
TASK_STATUS_LABELS = {
    "pending_accept": "待接收",
    "processing": "处理中",
    "pending_recheck": "待复查",
    "done": "已完成",
    "cancelled": "已取消",
}

# 逾期只针对待接收、处理中两类未完成任务（docs/05 §2.2）
OVERDUE_STATUSES = ("pending_accept", "processing")

# 处置反馈附件：落盘目录、单张上限与支持格式（docs/04 §6/§10）
FEEDBACK_DIR = SERVER_DIR.parent / "static" / "feedback"
MAX_FEEDBACK_BYTES = 5 * 1024 * 1024


def _detect_feedback_image(data: bytes) -> tuple[str, str] | None:
    """按魔数识别 JPG/PNG/WebP，返回 (扩展名, MIME)；不信任原始文件名与 Content-Type。"""
    if data[:3] == b"\xff\xd8\xff":
        return "jpg", "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png", "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", "image/webp"
    return None


def save_feedback_media(db: Session, user: User, task_id: int, data: bytes) -> dict:
    """上传处置反馈附件（docs/04 §6）：仅承接账号本人在任务处理中可传，不写库不写日志。"""
    task, _event, _camera = _load_task_scope(db, user, task_id)
    _require_assignee(task, user)
    if task.status != "processing":
        raise AppError(40901, "该任务状态已变更", 409, {"status": task.status})
    if not data:
        raise AppError(40001, "附件文件不能为空", 400)
    if len(data) > MAX_FEEDBACK_BYTES:
        raise AppError(40001, "附件大小不能超过 5MB", 400)
    detected = _detect_feedback_image(data)
    if detected is None:
        raise AppError(40001, "仅支持 JPG/PNG/WebP 图片", 400)
    ext, mime = detected

    FEEDBACK_DIR.mkdir(parents=True, exist_ok=True)
    name = ""
    for _ in range(5):
        name = f"{task.task_no}-{uuid.uuid4().hex[:8]}.{ext}"
        target = FEEDBACK_DIR / name
        try:
            with target.open("xb") as fh:
                fh.write(data)
            break
        except FileExistsError:
            name = ""
    if not name:
        raise AppError(50001, "服务器内部错误", 500)
    return {"path": f"/static/feedback/{name}", "fileSize": len(data), "mimeType": mime}


def _validate_feedback_media_paths(task_no: str, media_paths: list[str] | None) -> list[str] | None:
    """校验反馈提交的附件路径：必须属于本任务、格式安全且磁盘文件真实存在。"""
    if not media_paths:
        return None
    pattern = re.compile(rf"^/static/feedback/{re.escape(task_no)}-[A-Za-z0-9_-]+\.(jpg|png|webp)$")
    base_dir = FEEDBACK_DIR.resolve()
    for path in media_paths:
        if not isinstance(path, str) or not path.strip() or not pattern.match(path):
            raise AppError(40001, "附件路径不合法或文件不存在，请重新上传", 400)
        name = path.rsplit("/", 1)[-1]
        if ".." in name or "/" in name or "\\" in name:
            raise AppError(40001, "附件路径不合法或文件不存在，请重新上传", 400)
        target = (FEEDBACK_DIR / name).resolve()
        if not target.is_relative_to(base_dir) or not target.is_file():
            raise AppError(40001, "附件路径不合法或文件不存在，请重新上传", 400)
    return list(media_paths)


def _task_status_label(status: str | None) -> str | None:
    if status is None:
        return None
    return TASK_STATUS_LABELS.get(status, status)


def _is_overdue(task: DisposalTask, now: datetime) -> bool:
    return (
        task.status in OVERDUE_STATUSES
        and task.deadline is not None
        and task.deadline < now
    )


def _assert_task_scope(camera: Camera | None, user: User) -> None:
    """岗位账号只能访问本区域任务（区域即权限边界，docs/05 §1.6）。"""
    if user.account_type != "post":
        return
    if camera is None or camera.area_id is None or camera.area_id != user.area_id:
        raise AppError(40301, "无该操作权限", 403)


def _require_assignee(task: DisposalTask, user: User) -> None:
    """接单、追加进度、提交反馈只允许任务承接账号本人。"""
    if task.assignee_id != user.id:
        raise AppError(40301, "无该操作权限", 403)


def _load_task_scope(db: Session, user: User, task_id: int) -> tuple[DisposalTask, Event, Camera | None]:
    """取任务 + 关联事件 + 摄像头，任务不存在 40401，岗位账号跨区 40301。"""
    task = db.get(DisposalTask, task_id)
    if task is None:
        raise AppError(40401, "资源不存在", 404)
    event = db.get(Event, task.event_id)
    if event is None:
        raise AppError(40401, "资源不存在", 404)
    camera = db.get(Camera, event.camera_id)
    _assert_task_scope(camera, user)
    return task, event, camera


def _user_names(db: Session, ids: set[int]) -> dict[int, str]:
    ids = {i for i in ids if i is not None}
    if not ids:
        return {}
    return dict(db.execute(select(User.id, User.real_name).where(User.id.in_(ids))).all())


def _staff_names(db: Session, ids: set[int]) -> dict[int, str]:
    ids = {i for i in ids if i is not None}
    if not ids:
        return {}
    return dict(db.execute(select(Staff.id, Staff.name).where(Staff.id.in_(ids))).all())


def _task_base_fields(
    task: DisposalTask,
    event: Event,
    camera: Camera | None,
    users: dict[int, str],
    staffs: dict[int, str],
    now: datetime,
) -> dict:
    return {
        "id": task.id,
        "taskNo": task.task_no,
        "eventId": task.event_id,
        "eventNo": event.event_no,
        "eventType": event.event_type,
        "eventLabel": EVENT_LABELS.get(event.event_type, event.event_type),
        "title": task.title,
        "priority": task.priority,
        "deadline": to_local_iso(task.deadline),
        "status": task.status,
        "statusLabel": _task_status_label(task.status),
        "overdue": _is_overdue(task, now),
        "assigneeId": task.assignee_id,
        "assigneeName": users.get(task.assignee_id),
        "assignerId": task.assigner_id,
        "assignerName": users.get(task.assigner_id),
        "handlerStaffId": task.handler_staff_id,
        "handlerStaffName": staffs.get(task.handler_staff_id) if task.handler_staff_id is not None else None,
        "acceptedAt": to_local_iso(task.accepted_at),
        "submittedAt": to_local_iso(task.submitted_at),
        "finishedAt": to_local_iso(task.finished_at),
        "createdAt": to_local_iso(task.created_at),
    }


def list_tasks(
    db: Session,
    user: User,
    *,
    status: str | None = None,
    assignee_id: int | None = None,
    event_id: int | None = None,
    page: int = 1,
    size: int = 20,
) -> dict:
    """任务列表：多条件筛选 + 分页（size 上限 100）+ 岗位账号区域过滤。"""
    size = max(1, min(size, 100))
    conditions = []
    if status:
        conditions.append(DisposalTask.status == status)
    if assignee_id is not None:
        conditions.append(DisposalTask.assignee_id == assignee_id)
    if event_id is not None:
        conditions.append(DisposalTask.event_id == event_id)
    if user.account_type == "post":
        if user.area_id is None:
            return {"items": [], "total": 0, "page": page, "size": size}
        conditions.append(Camera.area_id == user.area_id)

    total = db.scalar(
        select(func.count())
        .select_from(DisposalTask)
        .join(Event, Event.id == DisposalTask.event_id)
        .join(Camera, Camera.id == Event.camera_id)
        .where(*conditions)
    )
    rows = db.execute(
        select(DisposalTask, Event, Camera)
        .join(Event, Event.id == DisposalTask.event_id)
        .join(Camera, Camera.id == Event.camera_id)
        .where(*conditions)
        .order_by(DisposalTask.created_at.desc(), DisposalTask.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    ).all()

    user_ids = {task.assignee_id for task, _, _ in rows} | {task.assigner_id for task, _, _ in rows}
    staff_ids = {task.handler_staff_id for task, _, _ in rows if task.handler_staff_id is not None}
    users = _user_names(db, user_ids)
    staffs = _staff_names(db, staff_ids)
    now = datetime.now()
    items = [_task_base_fields(task, event, camera, users, staffs, now) for task, event, camera in rows]
    return {"items": items, "total": total or 0, "page": page, "size": size}


def get_task(db: Session, user: User, task_id: int) -> dict:
    """任务详情：任务字段 + event 摘要 + progress[] + feedbacks[]。"""
    task, event, camera = _load_task_scope(db, user, task_id)
    now = datetime.now()
    users = _user_names(db, {task.assignee_id, task.assigner_id})
    staff_ids = {task.handler_staff_id} if task.handler_staff_id is not None else set()

    progress_rows = db.execute(
        select(TaskProgress, User.real_name, Staff.name)
        .select_from(TaskProgress)
        .outerjoin(User, User.id == TaskProgress.operator_id)
        .outerjoin(Staff, Staff.id == TaskProgress.staff_id)
        .where(TaskProgress.task_id == task_id)
        .order_by(TaskProgress.created_at, TaskProgress.id)
    ).all()
    staff_ids |= {row[0].staff_id for row in progress_rows if row[0].staff_id is not None}

    feedback_rows = db.execute(
        select(DisposalFeedback, User.real_name, Staff.name)
        .select_from(DisposalFeedback)
        .outerjoin(User, User.id == DisposalFeedback.submitter_id)
        .outerjoin(Staff, Staff.id == DisposalFeedback.staff_id)
        .where(DisposalFeedback.task_id == task_id)
        .order_by(DisposalFeedback.created_at, DisposalFeedback.id)
    ).all()
    staff_ids |= {row[0].staff_id for row in feedback_rows if row[0].staff_id is not None}
    staffs = _staff_names(db, staff_ids)

    area_name = None
    if camera is not None and camera.area_id is not None:
        area = db.get(Area, camera.area_id)
        area_name = area.name if area else None

    data = _task_base_fields(task, event, camera, users, staffs, now)
    data.update(
        {
            "content": task.content,
            "updatedAt": to_local_iso(task.updated_at),
            "event": {
                "id": event.id,
                "eventNo": event.event_no,
                "eventType": event.event_type,
                "eventLabel": EVENT_LABELS.get(event.event_type, event.event_type),
                "eventLevel": event.event_level,
                "eventStatus": event.status,
                "eventStatusLabel": STATUS_LABELS.get(event.status, event.status),
                "cameraName": camera.name if camera else None,
                "regionName": area_name,
                "snapshotUrl": f"/static/{event.snapshot_path}" if event.snapshot_path else None,
            },
            "progress": [
                {
                    "id": pr.id,
                    "action": pr.action,
                    "actionLabel": PROGRESS_ACTION_LABELS.get(pr.action, pr.action),
                    "fromStatus": pr.from_status,
                    "fromStatusLabel": _task_status_label(pr.from_status),
                    "toStatus": pr.to_status,
                    "toStatusLabel": _task_status_label(pr.to_status),
                    "operatorId": pr.operator_id,
                    "operatorName": operator_name,
                    "staffId": pr.staff_id,
                    "staffName": staffs.get(pr.staff_id) if pr.staff_id is not None else None,
                    "content": pr.content,
                    "createdAt": to_local_iso(pr.created_at),
                }
                for pr, operator_name, _staff_name in progress_rows
            ],
            "feedbacks": [
                {
                    "id": fb.id,
                    "submitterId": fb.submitter_id,
                    "submitterName": submitter_name,
                    "staffId": fb.staff_id,
                    "staffName": staffs.get(fb.staff_id) if fb.staff_id is not None else None,
                    "content": fb.content,
                    "result": fb.result,
                    "mediaPaths": fb.media_paths or [],
                    "createdAt": to_local_iso(fb.created_at),
                }
                for fb, submitter_name, _staff_name in feedback_rows
            ],
        }
    )
    return data


def _task_state_error(db: Session, task_id: int):
    """任务状态前置不满足或条件更新 0 行：回滚后重读当前状态并抛 40901。"""
    db.rollback()
    current = db.get(DisposalTask, task_id)
    raise AppError(40901, "该任务状态已变更", 409, {"status": current.status if current else None})


def _event_mismatch_error(db: Session, task_id: int, event_id: int):
    """任务已更新但事件条件更新 0 行：整体回滚并返回事件/任务不一致错误。"""
    db.rollback()
    current_task = db.get(DisposalTask, task_id)
    current_event = db.get(Event, event_id)
    raise AppError(
        40901,
        "事件状态与任务不一致，请刷新重试",
        409,
        {
            "status": current_task.status if current_task else None,
            "eventStatus": current_event.status if current_event else None,
        },
    )


def assign_task(db: Session, user: User, payload: CreateTaskIn, ip: str | None) -> dict:
    """人工指派（T4）：仅 pending_dispatch 事件可指派，生成任务并推动事件到 pending_accept。"""
    staff_id = resolve_staff_id(db, user, payload.staff_id)
    event, camera = _load_event_and_camera(db, payload.event_id)
    if event.status != "pending_dispatch":
        raise AppError(40901, "该事件不在待派发状态", 409, {"status": event.status})

    assignee = db.get(User, payload.assignee_id)
    if (
        assignee is None
        or assignee.deleted_at is not None
        or assignee.status != 1
        or "task:handle" not in get_user_permissions(db, assignee.id)
    ):
        raise AppError(40001, "参数校验失败：承接账号不可用或无权处理任务", 400)

    existing = db.execute(
        select(DisposalTask.id).where(
            DisposalTask.event_id == event.id,
            DisposalTask.status.in_(UNFINISHED_TASK_STATUSES),
        )
    ).first()
    if existing is not None:
        raise AppError(40901, "该事件已存在未完成任务", 409)

    now = datetime.now()
    priority = event.event_level if event.event_level in DEADLINE_MINUTES else "mid"
    area = db.get(Area, camera.area_id) if camera is not None and camera.area_id is not None else None
    task = DisposalTask(
        task_no=_next_task_no(db, now),
        event_id=event.id,
        assigner_id=user.id,
        assignee_id=assignee.id,
        title=_build_task_title(area, camera, event.event_type),
        content=TASK_CONTENT_TEMPLATES.get(event.event_type, "请到现场核实情况并处置。"),
        priority=priority,
        deadline=now + timedelta(minutes=DEADLINE_MINUTES[priority]),
        status="pending_accept",
    )

    result = db.execute(
        update(Event)
        .where(Event.id == event.id, Event.status == "pending_dispatch")
        .values(status="pending_accept", updated_at=now)
    )
    if result.rowcount == 0:
        db.rollback()
        current = db.get(Event, payload.event_id)
        raise AppError(40901, "该事件不在待派发状态", 409, {"status": current.status if current else None})

    db.add(task)
    db.flush()
    task_id = task.id
    db.add(
        TaskProgress(
            task_id=task_id,
            operator_id=user.id,
            staff_id=staff_id,
            action="create",
            from_status=None,
            to_status="pending_accept",
            content="管理员人工指派",
        )
    )
    db.add(
        SystemLog(
            user_id=user.id,
            module="task",
            action="task.assign",
            target_type="task",
            target_id=str(task_id),
            detail={
                "fromStatus": "pending_dispatch",
                "toStatus": "pending_accept",
                "taskNo": task.task_no,
                "assigneeId": assignee.id,
                "eventId": event.id,
            },
            ip=ip,
            success=1,
        )
    )
    db.commit()
    realtime_service.publish_event_updated(db, event)
    realtime_service.publish_task_assigned(db, task, event)
    return {
        "taskId": task_id,
        "taskNo": task.task_no,
        "eventId": event.id,
        "eventStatus": "pending_accept",
        "assigneeId": assignee.id,
        "assigneeName": assignee.real_name,
        "deadline": to_local_iso(task.deadline),
    }


def accept_task(db: Session, user: User, task_id: int, payload: AcceptIn, ip: str | None) -> dict:
    """接单（K1）：任务 pending_accept → processing，事件同步转移，登记实际处理人。"""
    task, event, _camera = _load_task_scope(db, user, task_id)
    _require_assignee(task, user)
    staff_id = resolve_staff_id(db, user, payload.staff_id)
    if task.status != "pending_accept":
        raise AppError(40901, "该任务状态已变更", 409, {"status": task.status})

    now = datetime.now()
    started_at = task.started_at or now
    result = db.execute(
        update(DisposalTask)
        .where(DisposalTask.id == task_id, DisposalTask.status == "pending_accept")
        .values(status="processing", accepted_at=now, started_at=started_at, handler_staff_id=staff_id)
    )
    if result.rowcount == 0:
        _task_state_error(db, task_id)

    event_result = db.execute(
        update(Event)
        .where(Event.id == task.event_id, Event.status == "pending_accept")
        .values(status="processing")
    )
    if event_result.rowcount == 0:
        _event_mismatch_error(db, task_id, task.event_id)

    db.add(
        TaskProgress(
            task_id=task_id,
            operator_id=user.id,
            staff_id=staff_id,
            action="accept",
            from_status="pending_accept",
            to_status="processing",
            content=None,
        )
    )
    db.add(
        SystemLog(
            user_id=user.id,
            module="task",
            action="task.accept",
            target_type="task",
            target_id=str(task_id),
            detail={"fromStatus": "pending_accept", "toStatus": "processing", "handlerStaffId": staff_id},
            ip=ip,
            success=1,
        )
    )
    db.commit()
    realtime_service.publish_event_updated(db, event)
    handler_staff = db.get(Staff, staff_id) if staff_id is not None else None
    return {
        "taskId": task_id,
        "status": "processing",
        "eventStatus": "processing",
        "handlerStaffId": staff_id,
        "handlerStaffName": handler_staff.name if handler_staff else None,
        "acceptedAt": to_local_iso(now),
    }


def add_progress(db: Session, user: User, task_id: int, payload: ProgressIn, ip: str | None) -> dict:
    """追加进度备注（K3）：沿用任务已登记的 handler_staff_id，状态不变。"""
    task, _event, _camera = _load_task_scope(db, user, task_id)
    _require_assignee(task, user)
    if task.status != "processing":
        raise AppError(40901, "该任务状态已变更", 409, {"status": task.status})

    progress = TaskProgress(
        task_id=task_id,
        operator_id=user.id,
        staff_id=task.handler_staff_id,
        action="note",
        from_status="processing",
        to_status="processing",
        content=payload.content,
    )
    db.add(progress)
    db.flush()
    progress_id = progress.id
    db.add(
        SystemLog(
            user_id=user.id,
            module="task",
            action="task.progress",
            target_type="task",
            target_id=str(task_id),
            detail={"fromStatus": "processing", "toStatus": "processing"},
            ip=ip,
            success=1,
        )
    )
    db.commit()
    return {"progressId": progress_id, "taskId": task_id, "status": "processing"}


def submit_feedback(db: Session, user: User, task_id: int, payload: FeedbackIn, ip: str | None) -> dict:
    """提交处置反馈（K4）：写 disposal_feedback，任务与事件同步转 pending_recheck。"""
    task, event, _camera = _load_task_scope(db, user, task_id)
    _require_assignee(task, user)
    staff_id = resolve_staff_id(db, user, payload.staff_id)
    if task.status != "processing":
        raise AppError(40901, "该任务状态已变更", 409, {"status": task.status})
    media_paths = _validate_feedback_media_paths(task.task_no, payload.media_paths)

    now = datetime.now()
    result = db.execute(
        update(DisposalTask)
        .where(DisposalTask.id == task_id, DisposalTask.status == "processing")
        .values(status="pending_recheck", submitted_at=now)
    )
    if result.rowcount == 0:
        _task_state_error(db, task_id)

    event_result = db.execute(
        update(Event)
        .where(Event.id == task.event_id, Event.status == "processing")
        .values(status="pending_recheck")
    )
    if event_result.rowcount == 0:
        _event_mismatch_error(db, task_id, task.event_id)

    feedback = DisposalFeedback(
        task_id=task_id,
        submitter_id=user.id,
        staff_id=staff_id,
        content=payload.content,
        result=payload.result,
        media_paths=media_paths,
    )
    db.add(feedback)
    db.flush()
    feedback_id = feedback.id
    db.add(
        TaskProgress(
            task_id=task_id,
            operator_id=user.id,
            staff_id=staff_id,
            action="submit",
            from_status="processing",
            to_status="pending_recheck",
            content="提交处置反馈",
        )
    )
    db.add(
        SystemLog(
            user_id=user.id,
            module="task",
            action="task.feedback",
            target_type="task",
            target_id=str(task_id),
            detail={
                "fromStatus": "processing",
                "toStatus": "pending_recheck",
                "feedbackId": feedback_id,
            },
            ip=ip,
            success=1,
        )
    )
    db.commit()
    realtime_service.publish_event_updated(db, event)
    return {
        "feedbackId": feedback_id,
        "taskId": task_id,
        "status": "pending_recheck",
        "eventStatus": "pending_recheck",
        "submittedAt": to_local_iso(now),
    }


def recheck_task(db: Session, user: User, task_id: int, payload: RecheckIn, ip: str | None) -> dict:
    """复查（K5 通过 / K6 退回）：写 event_review(recheck)，联动任务与事件状态。"""
    task, event, _camera = _load_task_scope(db, user, task_id)
    staff_id = resolve_staff_id(db, user, payload.staff_id)
    if payload.result == "return" and not payload.note:
        raise AppError(40001, "参数校验失败：退回时必须填写复查意见", 400)
    if task.status != "pending_recheck":
        raise AppError(40901, "该任务状态已变更", 409, {"status": task.status})

    now = datetime.now()
    if payload.result == "pass":
        task_to_status, event_to_status, progress_action = "done", "archived", "complete"
        task_values = {"status": "done", "finished_at": now}
    else:
        task_to_status, event_to_status, progress_action = "processing", "processing", "return"
        task_values = {"status": "processing"}

    result = db.execute(
        update(DisposalTask)
        .where(DisposalTask.id == task_id, DisposalTask.status == "pending_recheck")
        .values(**task_values)
    )
    if result.rowcount == 0:
        _task_state_error(db, task_id)

    event_result = db.execute(
        update(Event)
        .where(Event.id == task.event_id, Event.status == "pending_recheck")
        .values(status=event_to_status)
    )
    if event_result.rowcount == 0:
        _event_mismatch_error(db, task_id, task.event_id)

    review = EventReview(
        event_id=task.event_id,
        reviewer_id=user.id,
        staff_id=staff_id,
        review_type="recheck",
        result=payload.result,
        note=payload.note,
    )
    db.add(review)
    db.flush()
    review_id = review.id
    db.add(
        TaskProgress(
            task_id=task_id,
            operator_id=user.id,
            staff_id=staff_id,
            action=progress_action,
            from_status="pending_recheck",
            to_status=task_to_status,
            content=payload.note,
        )
    )
    db.add(
        SystemLog(
            user_id=user.id,
            module="task",
            action="task.recheck",
            target_type="task",
            target_id=str(task_id),
            detail={
                "result": payload.result,
                "fromStatus": "pending_recheck",
                "toStatus": task_to_status,
                "eventToStatus": event_to_status,
                "reviewId": review_id,
            },
            ip=ip,
            success=1,
        )
    )
    db.commit()
    realtime_service.publish_event_updated(db, event)
    if payload.result == "return":
        realtime_service.publish_task_assigned(db, task, event)
    return {
        "taskId": task_id,
        "status": task_to_status,
        "eventStatus": event_to_status,
        "result": payload.result,
        "reviewId": review_id,
    }


def cancel_task(db: Session, user: User, task_id: int, payload: CancelIn, ip: str | None) -> dict:
    """取消任务（K2/K7）：任务转 cancelled，事件退回 pending_dispatch（事件转移 T9）。"""
    task, event, _camera = _load_task_scope(db, user, task_id)
    staff_id = resolve_staff_id(db, user, payload.staff_id)
    from_status = task.status
    if from_status not in ("pending_accept", "processing"):
        raise AppError(40901, "该任务状态已变更", 409, {"status": from_status})

    result = db.execute(
        update(DisposalTask)
        .where(DisposalTask.id == task_id, DisposalTask.status.in_(["pending_accept", "processing"]))
        .values(status="cancelled")
    )
    if result.rowcount == 0:
        _task_state_error(db, task_id)

    event_result = db.execute(
        update(Event)
        .where(Event.id == task.event_id, Event.status == from_status)
        .values(status="pending_dispatch")
    )
    if event_result.rowcount == 0:
        _event_mismatch_error(db, task_id, task.event_id)

    db.add(
        TaskProgress(
            task_id=task_id,
            operator_id=user.id,
            staff_id=staff_id,
            action="cancel",
            from_status=from_status,
            to_status="cancelled",
            content=payload.reason,
        )
    )
    db.add(
        SystemLog(
            user_id=user.id,
            module="task",
            action="task.cancel",
            target_type="task",
            target_id=str(task_id),
            detail={
                "fromStatus": from_status,
                "toStatus": "cancelled",
                "eventFromStatus": from_status,
                "eventToStatus": "pending_dispatch",
                "reason": payload.reason,
                "taskNo": task.task_no,
                "eventId": task.event_id,
            },
            ip=ip,
            success=1,
        )
    )
    db.commit()
    db.refresh(event)
    realtime_service.publish_event_updated(db, event)
    return {
        "taskId": task_id,
        "taskNo": task.task_no,
        "status": "cancelled",
        "eventId": task.event_id,
        "eventStatus": "pending_dispatch",
        "reason": payload.reason,
    }
