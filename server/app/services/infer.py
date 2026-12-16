"""算法事件接收与健康检查（docs/04 §8）：按 eventKey 幂等落库，不改变人工状态机。"""

from datetime import datetime, timedelta
import logging

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import SERVER_DIR, settings
from app.core.database import SessionLocal
from app.core.exceptions import AppError
from app.models.camera import Camera
from app.models.detection_region import DetectionRegion
from app.models.detection_rule import DetectionRule
from app.models.event import Event
from app.models.event_media import EventMedia
from app.models.model_version import ModelVersion
from app.schemas.infer import HeartbeatIn, InferEventIn
from app.services.events import to_local_iso, to_local_naive
from app.services import realtime as realtime_service

STATIC_DIR = SERVER_DIR.parent / "static"
VALID_LEVELS = ("high", "mid", "low")
logger = logging.getLogger("campusguard.infer")


def _bad(message: str) -> AppError:
    """参数校验失败统一 40001，message 指出具体字段。"""
    return AppError(40001, f"参数校验失败：{message}", 400)


def _normalize_path(value: str | None, label: str) -> str | None:
    """相对 static/ 的媒体路径：去空白、空转 None，拒绝绝对路径与 ..，长度 ≤255。"""
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    if text.startswith("/") or ".." in text:
        raise _bad(f"{label}须为相对 static/ 的路径，不能以 / 开头或包含 ..")
    if len(text) > 255:
        raise _bad(f"{label}最多 255 个字符")
    return text


def _static_size(rel_path: str | None) -> int | None:
    """static/<rel_path> 存在时返回字节数，否则 None（不校验文件必须已在盘上）。"""
    if not rel_path:
        return None
    target = (STATIC_DIR / rel_path).resolve()
    try:
        # 解析后必须仍在 static/ 目录内（防路径穿越）
        target.relative_to(STATIC_DIR.resolve())
    except ValueError:
        return None
    if target.is_file():
        return target.stat().st_size
    return None


def _next_event_no(db: Session, day: str) -> str:
    """按日期生成下一个编号：该日期已有编号最大数字后缀 +1，无则 0001。"""
    prefix = f"AL-{day}-"
    rows = db.execute(select(Event.event_no).where(Event.event_no.like(f"{prefix}%"))).scalars().all()
    max_seq = 0
    for event_no in rows:
        suffix = event_no.rsplit("-", 1)[-1]
        if suffix.isdigit():
            max_seq = max(max_seq, int(suffix))
    return f"{prefix}{max_seq + 1:04d}"


def _upsert_media(db: Session, event_id: int, media_type: str, path: str) -> None:
    """同一事件同一媒体类型只保留一行：存在则更新路径与大小，否则插入。"""
    media = db.scalar(
        select(EventMedia)
        .where(EventMedia.event_id == event_id, EventMedia.media_type == media_type)
        .order_by(EventMedia.id)
        .limit(1)
    )
    size = _static_size(path)
    if media is not None:
        media.path = path
        media.file_size = size
        return
    db.add(
        EventMedia(
            event_id=event_id,
            media_type=media_type,
            path=path,
            offset_sec=0,
            file_size=size,
        )
    )


def _validate_and_resolve(db: Session, payload: InferEventIn) -> dict:
    """校验全部上报字段并解析摄像头/规则/区域/模型等关联值，失败不产生写入。"""
    event_key = (payload.event_key or "").strip()
    if not event_key:
        raise _bad("eventKey 不能为空")
    if payload.event_level is not None and payload.event_level not in VALID_LEVELS:
        raise _bad("eventLevel 只能为 high、mid 或 low")
    if payload.target_id is not None and len(payload.target_id.strip()) > 32:
        raise _bad("targetId 最多 32 个字符")
    if payload.bbox is not None and len(payload.bbox) != 4:
        raise _bad("bbox 须为 4 个数值 [x, y, w, h]")

    camera = db.scalar(select(Camera).where(Camera.code == payload.camera_code.strip()))
    if camera is None:
        raise _bad("摄像头不存在")
    rule = db.get(DetectionRule, payload.rule_id)
    if rule is None:
        raise _bad("规则不存在")
    if rule.camera_id != camera.id or rule.event_type != payload.event_type:
        raise _bad("规则与摄像头或事件类型不匹配")

    region_id = payload.region_id if payload.region_id is not None else rule.region_id
    if payload.region_id is not None:
        region = db.get(DetectionRegion, payload.region_id)
        if region is None or region.camera_id != camera.id:
            raise _bad("所属检测区域不存在或不属于该摄像头")

    model_version_id = payload.model_version_id
    if model_version_id is not None:
        if db.get(ModelVersion, model_version_id) is None:
            raise _bad("模型版本不存在")
    else:
        model = db.scalar(
            select(ModelVersion)
            .where(ModelVersion.model_type == rule.model_type, ModelVersion.is_active == 1)
            .order_by(ModelVersion.id)
            .limit(1)
        )
        model_version_id = model.id if model is not None else None

    snapshot_path = _normalize_path(payload.snapshot_path, "snapshotPath")
    clip_path = _normalize_path(payload.clip_path, "clipPath")
    level = payload.event_level or ((rule.level_rules or {}).get("default") or "mid")
    start_local = to_local_naive(payload.start_time)
    end_local = to_local_naive(payload.end_time) if payload.end_time is not None else None
    return {
        "event_key": event_key,
        "camera_id": camera.id,
        "camera_code": camera.code,
        "rule_id": rule.id,
        "region_id": region_id,
        "model_version_id": model_version_id,
        "event_type": payload.event_type,
        "event_level": level,
        "target_id": (payload.target_id.strip() if payload.target_id else None) or None,
        "start_local": start_local,
        "end_local": end_local,
        "duration_sec": payload.duration_sec,
        "confidence": payload.confidence,
        "snapshot_path": snapshot_path,
        "clip_path": clip_path,
    }


def _open_event(db: Session, payload: InferEventIn, values: dict) -> dict:
    """open：存在未结束同 key 事件幂等返回；否则新建事件与快照媒体，编号冲突重试。"""
    existing = db.scalar(
        select(Event)
        .where(Event.event_key == values["event_key"], Event.end_time.is_(None))
        .order_by(Event.id.desc())
        .limit(1)
        .with_for_update()
    )
    if existing is not None:
        event_id, event_no = existing.id, existing.event_no
        db.rollback()  # 释放行锁，不产生任何写入
        return {"eventId": event_id, "eventNo": event_no, "created": False}

    day = values["start_local"].strftime("%Y%m%d")
    last_error: Exception | None = None
    for _ in range(3):
        try:
            event_no = _next_event_no(db, day)
            event = Event(
                event_no=event_no,
                event_key=values["event_key"],
                camera_id=values["camera_id"],
                region_id=values["region_id"],
                rule_id=values["rule_id"],
                model_version_id=values["model_version_id"],
                target_id=values["target_id"],
                event_type=values["event_type"],
                event_level=values["event_level"],
                start_time=values["start_local"],
                end_time=None,
                duration_sec=values["duration_sec"],
                confidence=values["confidence"],
                status="pending",
                snapshot_path=values["snapshot_path"],
            )
            db.add(event)
            db.flush()  # 取 event.id 后再写 event_media
            if values["snapshot_path"]:
                _upsert_media(db, event.id, "snapshot", values["snapshot_path"])
            db.commit()
            db.refresh(event)
            realtime_service.publish_event_new(db, event)
            return {"eventId": event.id, "eventNo": event.event_no, "created": True}
        except IntegrityError as exc:
            # 并发下同一日期编号撞唯一键：回滚后重新取最大后缀重试
            db.rollback()
            last_error = exc
    raise AppError(40901, "事件编号冲突，请重试", 409) from last_error


def _update_or_close_event(db: Session, payload: InferEventIn, values: dict) -> dict:
    """update/close：按 eventKey 取最新事件更新推理字段与媒体，绝不改 status 与其他表。"""
    event = db.scalar(
        select(Event).where(Event.event_key == values["event_key"]).order_by(Event.id.desc()).limit(1)
    )
    if event is None:
        raise AppError(40401, "事件不存在", 404)

    if payload.state == "update":
        if values["end_local"] is not None:
            event.end_time = values["end_local"]
        event.duration_sec = values["duration_sec"]
        if values["confidence"] is not None:
            event.confidence = values["confidence"]
        if payload.event_level is not None:
            event.event_level = values["event_level"]
        if values["snapshot_path"] is not None:
            event.snapshot_path = values["snapshot_path"]
            _upsert_media(db, event.id, "snapshot", values["snapshot_path"])
    else:  # close
        end_local = values["end_local"] or datetime.now()
        duration = values["duration_sec"]
        if duration == 0:
            duration = max(0, int((end_local - event.start_time).total_seconds()))
        event.end_time = end_local
        event.duration_sec = duration
        if values["confidence"] is not None:
            event.confidence = values["confidence"]
        if payload.event_level is not None:
            event.event_level = values["event_level"]
        if values["snapshot_path"] is not None:
            event.snapshot_path = values["snapshot_path"]
            _upsert_media(db, event.id, "snapshot", values["snapshot_path"])
        if values["clip_path"] is not None:
            _upsert_media(db, event.id, "clip", values["clip_path"])

    db.commit()
    db.refresh(event)
    return {"eventId": event.id, "eventNo": event.event_no, "created": False}


def ingest_event(db: Session, payload: InferEventIn) -> dict:
    """POST /infer/events 入口：校验 → 按 state 分派；异常回滚不产生半成品。"""
    try:
        values = _validate_and_resolve(db, payload)
        if payload.state == "open":
            return _open_event(db, payload, values)
        return _update_or_close_event(db, payload, values)
    except AppError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise


def health(db: Session) -> dict:
    """GET /infer/health：返回服务就绪与摄像头数量，不写库。"""
    cameras = db.scalar(select(func.count()).select_from(Camera)) or 0
    return {"status": "up", "cameras": cameras, "gpu": settings.app_gpu_name}


def export_config(db: Session) -> dict:
    """GET /infer/config：把库内摄像头/区域/规则/启用模型导出为算法配置，不写库、不含凭据。"""
    cameras = db.execute(select(Camera).order_by(Camera.id)).scalars().all()
    cam_codes = {camera.id: camera.code for camera in cameras}
    regions = db.execute(select(DetectionRegion).order_by(DetectionRegion.id)).scalars().all()
    rules = db.execute(select(DetectionRule).order_by(DetectionRule.id)).scalars().all()

    models: dict[str, dict] = {}
    for model_type in ("general", "special"):
        model = db.scalar(
            select(ModelVersion)
            .where(ModelVersion.model_type == model_type, ModelVersion.is_active == 1)
            .order_by(ModelVersion.id.desc())
            .limit(1)
        )
        models[model_type] = {
            "id": model.id,
            "path": model.weights_path,
            # 训练 imgsz 与检测推理尺寸不同：检测版素材固定 480p、置信度下限固定 0.25
            "imgsz": 480,
            "confFloor": 0.25,
        } if model is not None else None

    return {
        "server": {
            "baseUrl": f"http://127.0.0.1:{settings.app_port}",
            "requestTimeoutSec": 2,
            "healthRetrySec": 3,
        },
        "models": models,
        "cameras": [
            {
                "code": camera.code,
                "name": camera.name,
                "enabled": bool(camera.enabled),
                "source": camera.source_path,
                "detect": camera.detect_path,
                "fps": 5,
            }
            for camera in cameras
        ],
        "regions": [
            {
                "id": region.id,
                "cameraCode": cam_codes.get(region.camera_id),
                "name": region.name,
                "regionType": region.region_type,
                "points": region.points,
                "bufferPx": region.buffer_px,
                "enabled": bool(region.enabled),
            }
            for region in regions
        ],
        "rules": [
            {
                "id": rule.id,
                "cameraCode": cam_codes.get(rule.camera_id),
                "regionId": rule.region_id,
                "eventType": rule.event_type,
                "modelType": rule.model_type,
                "classNames": rule.class_names,
                "confThreshold": float(rule.conf_threshold),
                "confirmFrames": rule.confirm_frames,
                "minDurationSec": rule.min_duration_sec,
                "maxGapFrames": rule.max_gap_frames,
                "stationaryThresholdPx": rule.stationary_threshold_px,
                "cooldownSec": rule.cooldown_sec,
                "activeStart": rule.active_start.strftime("%H:%M") if rule.active_start is not None else None,
                "activeEnd": rule.active_end.strftime("%H:%M") if rule.active_end is not None else None,
                "levelRules": rule.level_rules,
                "enabled": bool(rule.enabled),
            }
            for rule in rules
        ],
    }


def record_heartbeat(db: Session, payload: HeartbeatIn) -> dict:
    """POST /infer/heartbeat：只更新在线标记与心跳时间，不写日志、不碰其他档案字段。"""
    code = (payload.camera_code or "").strip()
    if not code:
        raise _bad("cameraCode 不能为空")
    if len(code) > 32:
        raise _bad("cameraCode 最多 32 个字符")
    camera = db.scalar(select(Camera).where(Camera.code == code))
    if camera is None:
        raise AppError(40401, "摄像头不存在", 404)
    if camera.enabled != 1:
        raise AppError(40901, "摄像头已停用，忽略心跳", 409)
    camera.status = 1
    camera.last_heartbeat = datetime.now()
    db.commit()
    db.refresh(camera)
    return {
        "cameraCode": camera.code,
        "status": camera.status,
        "lastHeartbeat": to_local_iso(camera.last_heartbeat),
    }


def scan_offline_cameras_once() -> int:
    """心跳超时扫描：把超时在线摄像头置 0，不改 last_heartbeat、不写日志。"""
    try:
        with SessionLocal() as db:
            threshold = datetime.now() - timedelta(seconds=settings.camera_heartbeat_timeout_sec)
            rows = db.execute(
                select(Camera).where(
                    Camera.status == 1,
                    Camera.last_heartbeat.is_not(None),
                    Camera.last_heartbeat < threshold,
                )
            ).scalars().all()
            for camera in rows:
                camera.status = 0
            if rows:
                db.commit()
            return len(rows)
    except Exception as exc:
        logger.warning("摄像头心跳超时扫描异常：%s", exc)
        return 0
