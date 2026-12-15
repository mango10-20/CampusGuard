"""检测规则与模型版本（docs/04 §4、docs/05 §4）：查询、增删改、校验与操作日志。"""

from datetime import datetime, time
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.models.camera import Camera
from app.models.detection_region import DetectionRegion
from app.models.detection_rule import DetectionRule
from app.models.model_version import ModelVersion
from app.models.user import User
from app.schemas.config import RuleIn
from app.services.areas import write_camera_log
from app.services.events import EVENT_LABELS, to_local_iso

# 事件类型 -> 使用的模型类型（docs/05 §4）
EVENT_TYPE_MODEL = {
    "fire": "special",
    "smoke": "special",
    "fall": "special",
    "intrusion": "general",
    "illegal_park": "general",
    "fire_lane": "general",
}
PRESENCE_TYPES = {"fire", "smoke", "fall"}  # 存在即事件：连续命中帧数确认
STATE_TYPES = {"intrusion", "illegal_park", "fire_lane"}  # 状态持续即事件：停留时长确认
# 默认分级（docs/05 §5.5）
DEFAULT_LEVEL = {
    "fire": "high",
    "smoke": "high",
    "fall": "mid",
    "intrusion": "high",
    "illegal_park": "mid",
    "fire_lane": "high",
}
# 历史遗留类 cloud 不参与任何事件规则判定（UC-14 业务规则 3）
EXCLUDED_CLASSES = {"cloud"}
LEVEL_VALUES = {"high", "mid", "low"}


def _bad(message: str) -> AppError:
    return AppError(40001, f"参数校验失败：{message}", 400)


def _serialize_rule(rule: DetectionRule, camera_name: str | None, region_name: str | None) -> dict:
    return {
        "id": rule.id,
        "cameraId": rule.camera_id,
        "cameraName": camera_name,
        "regionId": rule.region_id,
        "regionName": region_name,
        "eventType": rule.event_type,
        "eventLabel": EVENT_LABELS.get(rule.event_type, rule.event_type),
        "modelType": rule.model_type,
        "classNames": rule.class_names,
        "confThreshold": float(rule.conf_threshold) if rule.conf_threshold is not None else None,
        "confirmFrames": rule.confirm_frames,
        "minDurationSec": rule.min_duration_sec,
        "maxGapFrames": rule.max_gap_frames,
        "stationaryThresholdPx": rule.stationary_threshold_px,
        "cooldownSec": rule.cooldown_sec,
        "activeStart": rule.active_start.strftime("%H:%M") if rule.active_start is not None else None,
        "activeEnd": rule.active_end.strftime("%H:%M") if rule.active_end is not None else None,
        "levelRules": rule.level_rules,
        "enabled": rule.enabled,
        "updatedAt": to_local_iso(rule.updated_at),
    }


def _rule_item(db: Session, rule: DetectionRule) -> dict:
    camera = db.get(Camera, rule.camera_id)
    region = db.get(DetectionRegion, rule.region_id) if rule.region_id is not None else None
    return _serialize_rule(rule, camera.name if camera else None, region.name if region else None)


def list_rules(
    db: Session, *, camera_id: int | None = None, event_type: str | None = None
) -> list[dict]:
    conditions = []
    if camera_id is not None:
        conditions.append(DetectionRule.camera_id == camera_id)
    if event_type:
        conditions.append(DetectionRule.event_type == event_type)
    rules = (
        db.execute(select(DetectionRule).where(*conditions).order_by(DetectionRule.id)).scalars().all()
    )
    camera_ids = {rule.camera_id for rule in rules}
    region_ids = {rule.region_id for rule in rules if rule.region_id is not None}
    camera_names: dict[int, str] = {}
    if camera_ids:
        camera_names = dict(db.execute(select(Camera.id, Camera.name).where(Camera.id.in_(camera_ids))).all())
    region_names: dict[int, str] = {}
    if region_ids:
        region_names = dict(
            db.execute(select(DetectionRegion.id, DetectionRegion.name).where(DetectionRegion.id.in_(region_ids))).all()
        )
    return [
        _serialize_rule(rule, camera_names.get(rule.camera_id), region_names.get(rule.region_id))
        for rule in rules
    ]


def _parse_time(value: str | None, field_label: str) -> time | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).time()
        except ValueError:
            continue
    raise _bad(f"{field_label}格式应为 HH:MM 或 HH:MM:SS")


def _validate_confidence(value: float) -> Decimal:
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise _bad("置信度阈值需在 0–1 之间且最多 3 位小数")
    if dec < 0 or dec > 1 or -dec.as_tuple().exponent > 3:
        raise _bad("置信度阈值需在 0–1 之间且最多 3 位小数")
    return dec


def _validate_rule(db: Session, payload: RuleIn) -> dict:
    camera = db.get(Camera, payload.camera_id)
    if camera is None:
        raise _bad("摄像头不存在")
    event_type = (payload.event_type or "").strip()
    if event_type not in EVENT_TYPE_MODEL:
        raise _bad("事件类型不合法")
    model_type = EVENT_TYPE_MODEL[event_type]
    if payload.model_type is not None and payload.model_type.strip() != model_type:
        raise _bad("模型类型与事件类型不匹配")

    # 命中类别必须属于对应类型启用模型 classes（并排除遗留类 cloud）
    model = db.execute(
        select(ModelVersion)
        .where(ModelVersion.model_type == model_type, ModelVersion.is_active == 1)
        .order_by(ModelVersion.id.desc())
    ).scalars().first()
    if model is None:
        raise _bad("未找到启用的模型版本")
    allowed_classes = (set(model.classes or []) - EXCLUDED_CLASSES)
    raw_classes = payload.class_names
    if not isinstance(raw_classes, list) or not raw_classes:
        raise _bad("命中类别不能为空")
    class_names: list[str] = []
    for item in raw_classes:
        text = str(item).strip()
        if not text:
            continue
        if text in EXCLUDED_CLASSES:
            raise _bad("命中类别不能包含 cloud")
        if text not in allowed_classes:
            raise _bad("命中类别不属于该模型")
        if text not in class_names:
            class_names.append(text)
    if not class_names:
        raise _bad("命中类别不能为空")

    conf = _validate_confidence(payload.conf_threshold)
    if not 0 <= payload.confirm_frames <= 100:
        raise _bad("连续确认帧数需在 0–100 之间")
    if not 0 <= payload.min_duration_sec <= 3600:
        raise _bad("最短持续秒数需在 0–3600 之间")
    if not 0 <= payload.max_gap_frames <= 100:
        raise _bad("允许中断帧数需在 0–100 之间")
    if not 0 <= payload.stationary_threshold_px <= 200:
        raise _bad("静止阈值需在 0–200 之间")
    if not 0 <= payload.cooldown_sec <= 86400:
        raise _bad("冷却时间需在 0–86400 之间")

    # 两套确认机制互斥（docs/05 §4；intrusion 允许静止阈值为 0，与 seed 一致）
    if event_type in PRESENCE_TYPES:
        if payload.confirm_frames <= 0:
            raise _bad("火烟跌倒规则需设置连续确认帧数")
        if payload.stationary_threshold_px != 0:
            raise _bad("火烟跌倒规则的静止阈值必须为 0")
    else:
        if payload.confirm_frames != 0:
            raise _bad("跟踪类事件的连续确认帧数必须为 0")
        if event_type in ("illegal_park", "fire_lane") and payload.stationary_threshold_px <= 0:
            raise _bad("违停/通道占用规则的静止阈值必须大于 0")

    if payload.region_id is not None:
        region = db.get(DetectionRegion, payload.region_id)
        if region is None:
            raise _bad("检测范围不存在")
        if region.camera_id != camera.id:
            raise _bad("检测范围不属于该摄像头")

    active_start = _parse_time(payload.active_start, "生效开始时间")
    active_end = _parse_time(payload.active_end, "生效结束时间")
    if (active_start is None) != (active_end is None):
        raise _bad("生效开始与结束时间必须同时填写")
    if active_start is not None and active_end is not None and active_start >= active_end:
        raise _bad("生效开始时间需早于结束时间")

    if payload.level_rules is None:
        level_rules = {"default": DEFAULT_LEVEL[event_type]}
    else:
        if not isinstance(payload.level_rules, dict):
            raise _bad("默认分级不合法")
        if set(payload.level_rules.keys()) - {"default"} or payload.level_rules.get("default") not in LEVEL_VALUES:
            raise _bad("默认分级不合法")
        level_rules = {"default": payload.level_rules["default"]}

    if payload.enabled not in (0, 1):
        raise _bad("启用状态只能为 0 或 1")

    return {
        "camera_id": camera.id,
        "region_id": payload.region_id,
        "event_type": event_type,
        "model_type": model_type,
        "class_names": class_names,
        "conf_threshold": conf,
        "confirm_frames": payload.confirm_frames,
        "min_duration_sec": payload.min_duration_sec,
        "max_gap_frames": payload.max_gap_frames,
        "stationary_threshold_px": payload.stationary_threshold_px,
        "cooldown_sec": payload.cooldown_sec,
        "active_start": active_start,
        "active_end": active_end,
        "level_rules": level_rules,
        "enabled": payload.enabled,
    }


def create_rule(db: Session, user: User, payload: RuleIn, ip: str | None = None) -> dict:
    values = _validate_rule(db, payload)
    rule = DetectionRule(**values)
    db.add(rule)
    db.flush()
    write_camera_log(
        db,
        user_id=user.id,
        action="rule.create",
        target_type="detection_rule",
        target_id=str(rule.id),
        detail={"cameraId": rule.camera_id, "eventType": rule.event_type},
        ip=ip,
    )
    db.commit()
    return _rule_item(db, rule)


def update_rule(db: Session, user: User, rule_id: int, payload: RuleIn, ip: str | None = None) -> dict:
    rule = db.get(DetectionRule, rule_id)
    if rule is None:
        raise AppError(40401, "资源不存在", 404)
    values = _validate_rule(db, payload)
    for key, value in values.items():
        setattr(rule, key, value)
    write_camera_log(
        db,
        user_id=user.id,
        action="rule.update",
        target_type="detection_rule",
        target_id=str(rule.id),
        detail={"cameraId": rule.camera_id, "eventType": rule.event_type},
        ip=ip,
    )
    db.commit()
    return _rule_item(db, rule)


def delete_rule(db: Session, user: User, rule_id: int, ip: str | None = None) -> None:
    rule = db.get(DetectionRule, rule_id)
    if rule is None:
        raise AppError(40401, "资源不存在", 404)
    write_camera_log(
        db,
        user_id=user.id,
        action="rule.delete",
        target_type="detection_rule",
        target_id=str(rule.id),
        detail={"cameraId": rule.camera_id, "eventType": rule.event_type},
        ip=ip,
    )
    # 历史事件 event.rule_id 由外键 ON DELETE SET NULL 自动解绑，事件本身保留
    db.delete(rule)
    db.commit()


def _serialize_model(model: ModelVersion) -> dict:
    return {
        "id": model.id,
        "name": model.name,
        "modelType": model.model_type,
        "version": model.version,
        "weightsPath": model.weights_path,
        "classes": model.classes,
        "imgsz": model.imgsz,
        "map50": float(model.map50) if model.map50 is not None else None,
        "map50_95": float(model.map50_95) if model.map50_95 is not None else None,
        "isActive": model.is_active,
        "trainedAt": to_local_iso(model.trained_at),
        "createdAt": to_local_iso(model.created_at),
    }


def list_models(db: Session) -> list[dict]:
    models = db.execute(select(ModelVersion).order_by(ModelVersion.id)).scalars().all()
    return [_serialize_model(model) for model in models]


def active_models(db: Session) -> dict:
    result: dict[str, dict | None] = {"general": None, "special": None}
    for model_type in ("general", "special"):
        model = db.execute(
            select(ModelVersion)
            .where(ModelVersion.model_type == model_type, ModelVersion.is_active == 1)
            .order_by(ModelVersion.id.desc())
        ).scalars().first()
        result[model_type] = _serialize_model(model) if model is not None else None
    return result
