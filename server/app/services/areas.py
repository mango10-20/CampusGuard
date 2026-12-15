"""责任区域（保安亭）管理：列表与派发标记、增删改与操作日志（docs/04 §4）。"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.models.area import Area
from app.models.camera import Camera
from app.models.staff import Staff
from app.models.system_log import SystemLog
from app.models.user import User
from app.schemas.config import AreaIn


def _bad(message: str) -> AppError:
    return AppError(40001, f"参数校验失败：{message}", 400)


def write_camera_log(
    db: Session,
    *,
    user_id: int,
    action: str,
    target_type: str,
    target_id: str,
    detail: dict | None,
    ip: str | None,
) -> None:
    """配置域统一写 system_log（module=camera），由调用方在本事务内提交。"""
    db.add(
        SystemLog(
            user_id=user_id,
            module="camera",
            action=action,
            target_type=target_type,
            target_id=target_id,
            detail=detail,
            ip=ip,
            success=1,
        )
    )


def load_area_meta(db: Session) -> dict[int, dict]:
    """一次查询组装区域派发判据：岗位账号、启用人员数、摄像头数、是否可派发。"""
    areas = db.execute(select(Area).order_by(Area.id)).scalars().all()
    camera_rows = db.execute(
        select(Camera.area_id, func.count()).where(Camera.area_id.is_not(None)).group_by(Camera.area_id)
    ).all()
    camera_counts = {area_id: count for area_id, count in camera_rows}
    staff_rows = db.execute(
        select(Staff.area_id, func.count()).where(Staff.area_id.is_not(None), Staff.enabled == 1).group_by(Staff.area_id)
    ).all()
    staff_counts = {area_id: count for area_id, count in staff_rows}
    post_users = (
        db.execute(
            select(User)
            .where(
                User.account_type == "post",
                User.status == 1,
                User.deleted_at.is_(None),
                User.area_id.is_not(None),
            )
            .order_by(User.id)
        )
        .scalars()
        .all()
    )
    post_map: dict[int, User] = {}
    for user in post_users:
        post_map.setdefault(user.area_id, user)

    meta: dict[int, dict] = {}
    for area in areas:
        post = post_map.get(area.id)
        camera_count = camera_counts.get(area.id, 0)
        meta[area.id] = {
            "area": area,
            "name": area.name,
            "post": post,
            "staffCount": staff_counts.get(area.id, 0),
            "cameraCount": camera_count,
            # 可自动派发：区域启用 且 有摄像头 且 有启用岗位账号
            "assignable": bool(area.enabled == 1 and camera_count > 0 and post is not None),
        }
    return meta


def _serialize_area(meta_item: dict) -> dict:
    area: Area = meta_item["area"]
    post: User | None = meta_item["post"]
    return {
        "id": area.id,
        "code": area.code,
        "name": area.name,
        "description": area.description,
        "enabled": area.enabled,
        "postAccountId": post.id if post is not None else None,
        "postAccountName": post.real_name if post is not None else None,
        "staffCount": meta_item["staffCount"],
        "cameraCount": meta_item["cameraCount"],
        "assignable": meta_item["assignable"],
    }


def list_areas(db: Session) -> list[dict]:
    meta = load_area_meta(db)
    return [_serialize_area(meta[area_id]) for area_id in sorted(meta)]


def _get_area(db: Session, area_id: int) -> Area:
    area = db.get(Area, area_id)
    if area is None:
        raise AppError(40401, "资源不存在", 404)
    return area


def _validate_area(db: Session, payload: AreaIn, *, exclude_id: int | None = None) -> dict:
    code = (payload.code or "").strip()
    name = (payload.name or "").strip()
    description = (payload.description or "").strip() or None
    if not code:
        raise _bad("区域编码不能为空")
    if len(code) > 32:
        raise _bad("区域编码最多 32 个字符")
    if not name:
        raise _bad("区域名称不能为空")
    if len(name) > 64:
        raise _bad("区域名称最多 64 个字符")
    if description is not None and len(description) > 255:
        raise _bad("区域描述最多 255 个字符")
    if payload.enabled not in (0, 1):
        raise _bad("启用状态只能为 0 或 1")
    duplicate = db.execute(select(Area.id).where(Area.code == code)).scalar_one_or_none()
    if duplicate is not None and duplicate != exclude_id:
        raise AppError(40902, "区域编码已存在", 409)
    return {"code": code, "name": name, "description": description, "enabled": payload.enabled}


def create_area(db: Session, user: User, payload: AreaIn, ip: str | None = None) -> dict:
    values = _validate_area(db, payload)
    area = Area(**values)
    db.add(area)
    db.flush()
    write_camera_log(
        db,
        user_id=user.id,
        action="area.create",
        target_type="area",
        target_id=str(area.id),
        detail={"code": values["code"], "name": values["name"]},
        ip=ip,
    )
    db.commit()
    meta = load_area_meta(db)
    return _serialize_area(meta[area.id])


def update_area(db: Session, user: User, area_id: int, payload: AreaIn, ip: str | None = None) -> dict:
    area = _get_area(db, area_id)
    values = _validate_area(db, payload, exclude_id=area_id)
    area.code = values["code"]
    area.name = values["name"]
    area.description = values["description"]
    area.enabled = values["enabled"]
    write_camera_log(
        db,
        user_id=user.id,
        action="area.update",
        target_type="area",
        target_id=str(area.id),
        detail={"code": values["code"], "name": values["name"]},
        ip=ip,
    )
    db.commit()
    meta = load_area_meta(db)
    return _serialize_area(meta[area.id])


def delete_area(db: Session, user: User, area_id: int, ip: str | None = None) -> None:
    area = _get_area(db, area_id)
    camera_count = db.scalar(select(func.count()).select_from(Camera).where(Camera.area_id == area_id)) or 0
    if camera_count > 0:
        raise AppError(40901, "该区域下仍有摄像头，无法删除", 409)
    write_camera_log(
        db,
        user_id=user.id,
        action="area.delete",
        target_type="area",
        target_id=str(area.id),
        detail={"code": area.code, "name": area.name},
        ip=ip,
    )
    db.delete(area)
    db.commit()
