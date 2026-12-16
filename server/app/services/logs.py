"""操作日志查询（docs/04 §7）：按模块、操作人与时间筛选 + 分页。"""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.system_log import SystemLog
from app.models.user import User
from app.services.events import to_local_iso, to_local_naive

MODULE_LABELS = {
    "auth": "登录认证",
    "account": "账号管理",
    "event": "事件复核",
    "task": "处置任务",
    "camera": "摄像头与规则",
    "system": "系统",
}

ACTION_LABELS = {
    "auth.login": "登录",
    "auth.logout": "退出登录",
    "auth.password_change": "修改密码",
    "user.create": "新增账号",
    "user.update": "修改账号",
    "user.status": "启用/停用账号",
    "user.reset_password": "重置密码",
    "user.delete": "删除账号",
    "staff.create": "新增人员",
    "staff.update": "修改人员",
    "staff.status": "启用/停用人员",
    "event.review": "事件复核",
    "event.history_query": "历史事件查询",
    "task.assign": "人工指派",
    "task.accept": "接单",
    "task.progress": "追加进度",
    "task.feedback": "提交处置反馈",
    "task.recheck": "复查",
    "task.cancel": "取消任务",
    "area.create": "新增区域",
    "area.update": "修改区域",
    "area.delete": "删除区域",
    "camera.create": "新增摄像头",
    "camera.update": "修改摄像头",
    "camera.toggle": "启停分析",
    "region.create": "新增检测范围",
    "region.update": "修改检测范围",
    "region.delete": "删除检测范围",
    "rule.create": "新增规则",
    "rule.update": "修改规则",
    "rule.delete": "删除规则",
}


def list_logs(
    db: Session,
    *,
    module: str | None = None,
    user_id: int | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    page: int = 1,
    size: int = 20,
) -> dict:
    """日志列表：created_at 倒序（同刻 id 倒序），size 上限 100。"""
    size = max(1, min(size, 100))
    conditions = []
    if module:
        conditions.append(SystemLog.module == module)
    if user_id is not None:
        conditions.append(SystemLog.user_id == user_id)
    if start is not None:
        conditions.append(SystemLog.created_at >= to_local_naive(start))
    if end is not None:
        conditions.append(SystemLog.created_at <= to_local_naive(end))

    total = db.scalar(select(func.count()).select_from(SystemLog).where(*conditions)) or 0
    rows = db.execute(
        select(SystemLog, User.real_name)
        .select_from(SystemLog)
        .outerjoin(User, User.id == SystemLog.user_id)
        .where(*conditions)
        .order_by(SystemLog.created_at.desc(), SystemLog.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    ).all()

    items = [
        {
            "id": log.id,
            "userId": log.user_id,
            "userName": user_name,
            "module": log.module,
            "moduleLabel": MODULE_LABELS.get(log.module, log.module),
            "action": log.action,
            "actionLabel": ACTION_LABELS.get(log.action, log.action),
            "targetType": log.target_type,
            "targetId": log.target_id,
            "detail": log.detail,
            "ip": log.ip,
            "success": log.success,
            "createdAt": to_local_iso(log.created_at),
        }
        for log, user_name in rows
    ]
    return {"items": items, "total": total, "page": page, "size": size}
