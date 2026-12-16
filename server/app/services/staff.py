"""人员查询与人员档案维护（docs/04 §3 GET/POST/PUT/PATCH /staff）。

默认 list_staff 只返回在岗人员 {id,name} 供复核/接单选人；
人员档案（含离职）通过 list_staff_manage 提供给账号管理/人员档案页。
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.models.area import Area
from app.models.staff import Staff
from app.models.user import User
from app.schemas.accounts import StaffIn, StaffStatusIn
from app.services.users import write_account_log


def _bad(message: str) -> AppError:
    """参数校验失败统一 40001。"""
    return AppError(40001, f"参数校验失败：{message}", 400)


def list_staff(db: Session, area_id: int | None = None) -> list[dict]:
    """返回在岗（enabled=1）人员，可按区域过滤，按 id 升序（保持选人下拉精确 {id,name}）。"""
    query = select(Staff).where(Staff.enabled == 1)
    if area_id is not None:
        query = query.where(Staff.area_id == area_id)
    staff_rows = db.execute(query.order_by(Staff.id)).scalars().all()
    return [{"id": staff.id, "name": staff.name} for staff in staff_rows]


def _serialize_staff(staff: Staff, area_name: str | None) -> dict:
    """人员档案项：含电话、常驻区域与在职状态。"""
    return {
        "id": staff.id,
        "name": staff.name,
        "phone": staff.phone,
        "areaId": staff.area_id,
        "areaName": area_name,
        "enabled": staff.enabled,
    }


def list_staff_manage(db: Session, area_id: int | None = None) -> list[dict]:
    """人员档案列表（含离职人员），按 id 升序，可选 areaId 过滤；一次查询补区域名称。"""
    query = select(Staff)
    if area_id is not None:
        query = query.where(Staff.area_id == area_id)
    staff_rows = db.execute(query.order_by(Staff.id)).scalars().all()
    area_ids = {staff.area_id for staff in staff_rows if staff.area_id is not None}
    area_names: dict[int, str] = {}
    if area_ids:
        area_names = dict(db.execute(select(Area.id, Area.name).where(Area.id.in_(area_ids))).all())
    return [
        _serialize_staff(staff, area_names.get(staff.area_id) if staff.area_id is not None else None)
        for staff in staff_rows
    ]


def _get_staff(db: Session, staff_id: int) -> Staff:
    """取人员，不存在返回 40401。"""
    staff = db.get(Staff, staff_id)
    if staff is None:
        raise AppError(40401, "资源不存在", 404)
    return staff


def _validate_staff(db: Session, payload: StaffIn) -> dict:
    """校验人员字段：姓名必填 ≤32、电话 ≤20、常驻区域非空时必须存在。"""
    name = (payload.name or "").strip()
    if not name:
        raise _bad("姓名不能为空")
    if len(name) > 32:
        raise _bad("姓名最长为 32 个字符")
    phone = (payload.phone or "").strip() or None
    if phone is not None and len(phone) > 20:
        raise _bad("联系电话最长为 20 个字符")
    area_id = payload.area_id
    if area_id is not None and db.get(Area, area_id) is None:
        raise _bad("所属区域不存在")
    return {"name": name, "phone": phone, "area_id": area_id}


def _detail_item(db: Session, staff: Staff) -> dict:
    """单个人员项：补常驻区域名称。"""
    area_name = db.scalar(select(Area.name).where(Area.id == staff.area_id)) if staff.area_id is not None else None
    return _serialize_staff(staff, area_name)


def create_staff(db: Session, operator: User, payload: StaffIn, ip: str | None = None) -> dict:
    """新增人员：默认在职（enabled=1），写 staff.create 日志。"""
    values = _validate_staff(db, payload)
    staff = Staff(
        name=values["name"],
        phone=values["phone"],
        area_id=values["area_id"],
        enabled=1,
    )
    db.add(staff)
    db.flush()
    write_account_log(
        db,
        user_id=operator.id,
        action="staff.create",
        target_type="staff",
        target_id=str(staff.id),
        detail={"name": values["name"]},
        ip=ip,
    )
    db.commit()
    db.refresh(staff)
    return _detail_item(db, staff)


def update_staff(
    db: Session,
    operator: User,
    staff_id: int,
    payload: StaffIn,
    ip: str | None = None,
) -> dict:
    """修改人员姓名/电话/常驻区域，不改在职状态；写 staff.update 日志。"""
    staff = _get_staff(db, staff_id)
    values = _validate_staff(db, payload)
    staff.name = values["name"]
    staff.phone = values["phone"]
    staff.area_id = values["area_id"]
    write_account_log(
        db,
        user_id=operator.id,
        action="staff.update",
        target_type="staff",
        target_id=str(staff.id),
        detail={"name": values["name"]},
        ip=ip,
    )
    db.commit()
    db.refresh(staff)
    return _detail_item(db, staff)


def set_staff_status(
    db: Session,
    operator: User,
    staff_id: int,
    payload: StaffStatusIn,
    ip: str | None = None,
) -> dict:
    """在职/离职切换：enabled 只能为 0/1；离职后不再出现在选人下拉，历史记录仍按 staff_id 保留姓名。"""
    if payload.enabled not in (0, 1):
        raise _bad("人员状态只能为 0 或 1")
    staff = _get_staff(db, staff_id)
    staff.enabled = payload.enabled
    write_account_log(
        db,
        user_id=operator.id,
        action="staff.status",
        target_type="staff",
        target_id=str(staff.id),
        detail={"name": staff.name, "enabled": payload.enabled},
        ip=ip,
    )
    db.commit()
    db.refresh(staff)
    return _detail_item(db, staff)
