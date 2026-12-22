"""检测任务：上传视频落盘、创建/启动/查询、算法领取与完成（docs/04 §4.x、§8.x）。"""

import uuid
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import SERVER_DIR
from app.core.exceptions import AppError
from app.models.camera import Camera
from app.models.detection_region import DetectionRegion
from app.models.detection_rule import DetectionRule
from app.models.detection_task import DetectionTask
from app.services.events import to_local_iso

STATIC_DIR = SERVER_DIR.parent / "static"
UPLOAD_DIR = STATIC_DIR / "uploads"
MAX_VIDEO_BYTES = 50 * 1024 * 1024
ALLOWED_EXT = {"mp4", "avi", "mov"}
VALID_STATUSES = ("pending", "queued", "running", "done", "failed")


def _bad(message: str) -> AppError:
    return AppError(40001, f"参数校验失败：{message}", 400)


def _serialize(task: DetectionTask, camera_code: str | None = None) -> dict:
    return {
        "taskId": task.id,
        "cameraId": task.camera_id,
        "cameraCode": camera_code or "",
        "status": task.status,
        "eventCount": task.event_count,
        "createdAt": to_local_iso(task.created_at),
        "startedAt": to_local_iso(task.started_at),
        "finishedAt": to_local_iso(task.finished_at),
        "errorMessage": task.error_message,
        "sourcePath": task.source_path,
    }


def _camera_code(db: Session, camera_id: int) -> str:
    camera = db.get(Camera, camera_id)
    return camera.code if camera is not None else ""


# ---------------------------------------------------------------- 上传与创建

def upload_video(db: Session, camera_id: int, filename: str | None, data: bytes) -> dict:
    """上传单文件视频：仅扩展名与大小校验，服务端生成唯一文件名，落盘并建 pending 任务。"""
    camera = db.get(Camera, camera_id)
    if camera is None:
        raise AppError(40401, "摄像头不存在", 404)
    if not data:
        raise _bad("视频文件不能为空")
    if len(data) > MAX_VIDEO_BYTES:
        raise _bad("视频大小不能超过 50MB")
    suffix = Path(filename or "").suffix.lower().lstrip(".")
    if suffix not in ALLOWED_EXT:
        raise _bad("仅支持 mp4/avi/mov 视频")

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    stored_name = ""
    for _ in range(5):
        candidate = f"cam{camera_id}-{uuid.uuid4().hex[:12]}.{suffix}"
        target = UPLOAD_DIR / candidate
        try:
            with target.open("xb") as fh:
                fh.write(data)
            stored_name = candidate
            break
        except FileExistsError:
            continue
    if not stored_name:
        raise AppError(50001, "服务器内部错误", 500)

    source_path = f"uploads/{stored_name}"
    task = DetectionTask(camera_id=camera_id, source_path=source_path, status="pending")
    try:
        db.add(task)
        db.commit()
        db.refresh(task)
    except Exception:
        # 落库失败时回滚已写文件，避免孤儿文件
        (UPLOAD_DIR / stored_name).unlink(missing_ok=True)
        db.rollback()
        raise
    return {
        "taskId": task.id,
        "sourcePath": source_path,
        "fileName": stored_name,
        "fileSize": len(data),
        "status": task.status,
    }


# ---------------------------------------------------------------- 前端接口

def start_task(db: Session, task_id: int) -> dict:
    """启动 pending 任务：置 queued。非 pending 抛 40901 并带当前状态。"""
    task = db.get(DetectionTask, task_id)
    if task is None:
        raise AppError(40401, "任务不存在", 404)
    if task.status != "pending":
        raise AppError(40901, "任务状态不允许启动", 409, {"status": task.status})
    task.status = "queued"
    db.commit()
    db.refresh(task)
    return _serialize(task, _camera_code(db, task.camera_id))


def list_tasks(db: Session, camera_id: int | None = None, limit: int = 50) -> list[dict]:
    """任务列表：可按摄像头过滤，按创建时间倒序；limit 上限 100。"""
    stmt = select(DetectionTask)
    if camera_id is not None:
        stmt = stmt.where(DetectionTask.camera_id == camera_id)
    stmt = stmt.order_by(DetectionTask.created_at.desc(), DetectionTask.id.desc()).limit(max(1, min(100, limit)))
    tasks = db.execute(stmt).scalars().all()
    codes = {c.id: c.code for c in db.execute(select(Camera)).scalars().all()}
    return [_serialize(t, codes.get(t.camera_id, "")) for t in tasks]


def get_task(db: Session, task_id: int) -> dict:
    task = db.get(DetectionTask, task_id)
    if task is None:
        raise AppError(40401, "任务不存在", 404)
    return _serialize(task, _camera_code(db, task.camera_id))


# ---------------------------------------------------------------- 算法内部接口

def claim_next_task(db: Session) -> dict | None:
    """领取一条 queued 任务：置 running、写 started_at，返回含摄像头与规则的详情。"""
    task = db.scalar(
        select(DetectionTask).where(DetectionTask.status == "queued").order_by(DetectionTask.id).limit(1)
    )
    if task is None:
        return None
    camera = db.get(Camera, task.camera_id)
    if camera is None:
        # 摄像头已删除（外键级联一般会先删任务），兜底跳过并标记失败
        task.status = "failed"
        task.error_message = "绑定摄像头不存在"
        task.finished_at = datetime.now()
        db.commit()
        return None
    task.status = "running"
    task.started_at = datetime.now()
    db.commit()
    db.refresh(task)
    rules = db.execute(
        select(DetectionRule).where(DetectionRule.camera_id == task.camera_id, DetectionRule.enabled == 1)
    ).scalars().all()
    regions = db.execute(
        select(DetectionRegion).where(
            DetectionRegion.camera_id == task.camera_id, DetectionRegion.enabled == 1
        ).order_by(DetectionRegion.id)
    ).scalars().all()
    detail = _serialize(task, camera.code)
    detail["rules"] = [
        {
            "id": r.id,
            "regionId": r.region_id,
            "cameraCode": camera.code,
            "eventType": r.event_type,
            "modelType": r.model_type,
            "classNames": r.class_names,
            "confThreshold": float(r.conf_threshold),
            "confirmFrames": r.confirm_frames,
            "minDurationSec": r.min_duration_sec,
            "maxGapFrames": r.max_gap_frames,
            "stationaryThresholdPx": r.stationary_threshold_px,
            "cooldownSec": r.cooldown_sec,
            "levelRules": r.level_rules,
        }
        for r in rules
    ]
    # 任务自带区域快照：页面改区域后新任务立即反映，不依赖算法侧本地配置
    detail["regions"] = [
        {
            "id": reg.id,
            "cameraCode": camera.code,
            "points": reg.points,
            "bufferPx": reg.buffer_px,
            "enabled": bool(reg.enabled),
        }
        for reg in regions
    ]
    return detail


def finish_task(db: Session, task_id: int, event_count: int, error_message: str | None = None) -> dict:
    """完成回执：running -> done/failed，写 event_count 与 finished_at。"""
    task = db.get(DetectionTask, task_id)
    if task is None:
        raise AppError(40401, "任务不存在", 404)
    if task.status != "running":
        raise AppError(40901, "任务状态不允许回执", 409, {"status": task.status})
    failed = bool(error_message and error_message.strip())
    task.status = "failed" if failed else "done"
    task.event_count = event_count
    task.error_message = error_message if failed else None
    task.finished_at = datetime.now()
    db.commit()
    db.refresh(task)
    return _serialize(task, _camera_code(db, task.camera_id))
