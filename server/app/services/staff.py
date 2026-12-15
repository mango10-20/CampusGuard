"""人员查询：复核/接单等动作的选人数据源（docs/04 §3 GET /staff）。"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.staff import Staff


def list_staff(db: Session, area_id: int | None = None) -> list[dict]:
    """返回在岗（enabled=1）人员，可按区域过滤，按 id 升序。"""
    query = select(Staff).where(Staff.enabled == 1)
    if area_id is not None:
        query = query.where(Staff.area_id == area_id)
    staff_rows = db.execute(query.order_by(Staff.id)).scalars().all()
    return [{"id": staff.id, "name": staff.name} for staff in staff_rows]
