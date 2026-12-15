"""摄像头与检测范围（画面多边形）管理（docs/04 §4）。"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.models.area import Area
from app.models.camera import Camera
from app.models.detection_region import DetectionRegion
from app.models.user import User
from app.schemas.config import CameraIn, CameraStatusIn, RegionIn, RegionUpdateIn
from app.services.areas import load_area_meta, write_camera_log
from app.services.events import to_local_iso

REGION_TYPES = {"forbidden", "parking", "fire_lane", "monitor"}
DISPATCH_WARNING = "该摄像头事件将无法自动派发"


def _bad(message: str) -> AppError:
    return AppError(40001, f"参数校验失败：{message}", 400)


def _serialize_camera(camera: Camera, meta: dict[int, dict]) -> dict:
    area_info = meta.get(camera.area_id) if camera.area_id is not None else None
    return {
        "id": camera.id,
        "code": camera.code,
        "name": camera.name,
        "areaId": camera.area_id,
        "areaName": area_info["name"] if area_info else None,
        "areaAssignable": bool(area_info and area_info["assignable"]),
        "scene": camera.scene,
        "sourceType": camera.source_type,
        "sourcePath": camera.source_path,
        "detectPath": camera.detect_path,
        "fpsOriginal": camera.fps_original,
        "status": camera.status,
        "lastHeartbeat": to_local_iso(camera.last_heartbeat),
        "thumbPath": camera.thumb_path,
        "thumbUrl": f"/static/{camera.thumb_path}" if camera.thumb_path else None,
        "enabled": camera.enabled,
    }


def _dispatch_warning(camera: Camera, meta: dict[int, dict]) -> str | None:
    if camera.area_id is None:
        return DISPATCH_WARNING
    area_info = meta.get(camera.area_id)
    if area_info is None or not area_info["assignable"]:
        return DISPATCH_WARNING
    return None


def list_cameras(db: Session) -> list[dict]:
    meta = load_area_meta(db)
    cameras = db.execute(select(Camera).order_by(Camera.id)).scalars().all()
    return [_serialize_camera(camera, meta) for camera in cameras]


def _get_camera(db: Session, camera_id: int) -> Camera:
    camera = db.get(Camera, camera_id)
    if camera is None:
        raise AppError(40401, "资源不存在", 404)
    return camera


def _validate_camera(db: Session, payload: CameraIn, *, exclude_id: int | None = None) -> dict:
    code = (payload.code or "").strip()
    name = (payload.name or "").strip()
    scene = (payload.scene or "").strip() or None
    source_path = (payload.source_path or "").strip() or None
    detect_path = (payload.detect_path or "").strip() or None
    if not code:
        raise _bad("摄像头编号不能为空")
    if len(code) > 32:
        raise _bad("摄像头编号最多 32 个字符")
    if not name:
        raise _bad("摄像头名称不能为空")
    if len(name) > 64:
        raise _bad("摄像头名称最多 64 个字符")
    if scene is not None and len(scene) > 32:
        raise _bad("场景类型最多 32 个字符")
    if source_path is not None and len(source_path) > 255:
        raise _bad("原始素材路径最多 255 个字符")
    if detect_path is not None and len(detect_path) > 255:
        raise _bad("检测版素材路径最多 255 个字符")
    if payload.source_type not in (1, 2):
        raise _bad("素材来源只能为 1（本地视频）或 2（RTSP）")
    if not 1 <= payload.fps_original <= 120:
        raise _bad("原始帧率需在 1–120 之间")
    if payload.area_id is not None and db.get(Area, payload.area_id) is None:
        raise _bad("所属区域不存在")
    duplicate = db.execute(select(Camera.id).where(Camera.code == code)).scalar_one_or_none()
    if duplicate is not None and duplicate != exclude_id:
        raise AppError(40902, "摄像头编号已存在", 409)
    return {
        "code": code,
        "name": name,
        "area_id": payload.area_id,
        "scene": scene,
        "source_type": payload.source_type,
        "source_path": source_path,
        "detect_path": detect_path,
        "fps_original": payload.fps_original,
    }


def create_camera(db: Session, user: User, payload: CameraIn, ip: str | None = None) -> dict:
    values = _validate_camera(db, payload)
    camera = Camera(**values, status=0, enabled=1)
    db.add(camera)
    db.flush()
    write_camera_log(
        db,
        user_id=user.id,
        action="camera.create",
        target_type="camera",
        target_id=str(camera.id),
        detail={"code": values["code"], "name": values["name"]},
        ip=ip,
    )
    db.commit()
    meta = load_area_meta(db)
    data = _serialize_camera(camera, meta)
    data["dispatchWarning"] = _dispatch_warning(camera, meta)
    return data


def update_camera(db: Session, user: User, camera_id: int, payload: CameraIn, ip: str | None = None) -> dict:
    camera = _get_camera(db, camera_id)
    values = _validate_camera(db, payload, exclude_id=camera_id)
    for key, value in values.items():
        setattr(camera, key, value)
    write_camera_log(
        db,
        user_id=user.id,
        action="camera.update",
        target_type="camera",
        target_id=str(camera.id),
        detail={"code": values["code"], "name": values["name"]},
        ip=ip,
    )
    db.commit()
    meta = load_area_meta(db)
    data = _serialize_camera(camera, meta)
    data["dispatchWarning"] = _dispatch_warning(camera, meta)
    return data


def toggle_camera_status(
    db: Session, user: User, camera_id: int, payload: CameraStatusIn, ip: str | None = None
) -> dict:
    if payload.enabled not in (0, 1):
        raise _bad("分析开关只能为 0 或 1")
    camera = _get_camera(db, camera_id)
    camera.enabled = payload.enabled
    # 只改分析开关 enabled，不动在线状态 status / last_heartbeat（只由心跳更新）
    write_camera_log(
        db,
        user_id=user.id,
        action="camera.toggle",
        target_type="camera",
        target_id=str(camera.id),
        detail={"code": camera.code, "enabled": payload.enabled},
        ip=ip,
    )
    db.commit()
    meta = load_area_meta(db)
    return _serialize_camera(camera, meta)


def list_regions(db: Session, camera_id: int) -> list[dict]:
    if db.get(Camera, camera_id) is None:
        raise AppError(40401, "资源不存在", 404)
    rows = (
        db.execute(select(DetectionRegion).where(DetectionRegion.camera_id == camera_id).order_by(DetectionRegion.id))
        .scalars()
        .all()
    )
    return [_serialize_region(region) for region in rows]


def _serialize_region(region: DetectionRegion) -> dict:
    return {
        "id": region.id,
        "cameraId": region.camera_id,
        "name": region.name,
        "regionType": region.region_type,
        "points": region.points,
        "bufferPx": region.buffer_px,
        "enabled": region.enabled,
    }


def _validate_region(payload: RegionIn | RegionUpdateIn) -> dict:
    name = (payload.name or "").strip()
    if not name:
        raise _bad("检测范围名称不能为空")
    if len(name) > 64:
        raise _bad("检测范围名称最多 64 个字符")
    if payload.region_type not in REGION_TYPES:
        raise _bad("检测范围类型不合法")
    points = payload.points
    if not isinstance(points, list) or len(points) < 3:
        raise _bad("检测范围至少需要 3 个顶点")
    normalized: list[list[float]] = []
    for point in points:
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise _bad("检测范围每个顶点需为 [x,y]")
        x, y = point
        if not isinstance(x, (int, float)) or not isinstance(y, (int, float)) or isinstance(x, bool) or isinstance(y, bool):
            raise _bad("检测范围顶点坐标必须为数字")
        if not (0 <= x <= 1 and 0 <= y <= 1):
            raise _bad("检测范围顶点坐标必须在 0–1 之间")
        normalized.append([round(float(x), 4), round(float(y), 4)])
    if not 0 <= payload.buffer_px <= 200:
        raise _bad("缓冲像素需在 0–200 之间")
    if payload.enabled not in (0, 1):
        raise _bad("启用状态只能为 0 或 1")
    return {
        "name": name,
        "region_type": payload.region_type,
        "points": normalized,
        "buffer_px": payload.buffer_px,
        "enabled": payload.enabled,
    }


def create_region(db: Session, user: User, payload: RegionIn, ip: str | None = None) -> dict:
    camera = db.get(Camera, payload.camera_id)
    if camera is None:
        raise _bad("摄像头不存在")
    values = _validate_region(payload)
    region = DetectionRegion(camera_id=camera.id, **values)
    db.add(region)
    db.flush()
    write_camera_log(
        db,
        user_id=user.id,
        action="region.create",
        target_type="detection_region",
        target_id=str(region.id),
        detail={"cameraId": camera.id, "name": values["name"]},
        ip=ip,
    )
    db.commit()
    return _serialize_region(region)


def update_region(db: Session, user: User, region_id: int, payload: RegionUpdateIn, ip: str | None = None) -> dict:
    region = db.get(DetectionRegion, region_id)
    if region is None:
        raise AppError(40401, "资源不存在", 404)
    values = _validate_region(payload)
    for key, value in values.items():
        setattr(region, key, value)
    write_camera_log(
        db,
        user_id=user.id,
        action="region.update",
        target_type="detection_region",
        target_id=str(region.id),
        detail={"cameraId": region.camera_id, "name": values["name"]},
        ip=ip,
    )
    db.commit()
    return _serialize_region(region)


def delete_region(db: Session, user: User, region_id: int, ip: str | None = None) -> None:
    region = db.get(DetectionRegion, region_id)
    if region is None:
        raise AppError(40401, "资源不存在", 404)
    write_camera_log(
        db,
        user_id=user.id,
        action="region.delete",
        target_type="detection_region",
        target_id=str(region.id),
        detail={"cameraId": region.camera_id, "name": region.name},
        ip=ip,
    )
    # rule.region_id / event.region_id 由外键 ON DELETE SET NULL 自动解绑
    db.delete(region)
    db.commit()
