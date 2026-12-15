"""检测规则与模型版本路由（/api/v1/rules*、/api/v1/models*）。"""

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_permissions
from app.core.responses import ok
from app.models.user import User
from app.schemas.config import RuleIn
from app.services import rules as rule_service

router = APIRouter(tags=["config"])


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("/rules")
def list_rules(
    camera_id: int | None = Query(default=None, alias="cameraId"),
    event_type: str | None = Query(default=None, alias="eventType"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("rule:view")),
):
    """检测规则列表：按 cameraId / eventType 过滤，按 id 升序返回数组。"""
    return ok(rule_service.list_rules(db, camera_id=camera_id, event_type=event_type))


@router.post("/rules")
def create_rule(
    payload: RuleIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("rule:manage")),
):
    """新增检测规则（rule:manage）。"""
    return ok(rule_service.create_rule(db, current_user, payload, _client_ip(request)))


@router.put("/rules/{rule_id}")
def update_rule(
    rule_id: int,
    payload: RuleIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("rule:manage")),
):
    """修改检测规则（全量字段，同新增校验）。"""
    return ok(rule_service.update_rule(db, current_user, rule_id, payload, _client_ip(request)))


@router.delete("/rules/{rule_id}")
def delete_rule(
    rule_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("rule:manage")),
):
    """删除检测规则（历史事件 rule_id 由外键置空，不删除事件）。"""
    rule_service.delete_rule(db, current_user, rule_id, _client_ip(request))
    return ok(None)


@router.get("/models")
def list_models(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("rule:view")),
):
    """模型版本列表（只读）。"""
    return ok(rule_service.list_models(db))


@router.get("/models/active")
def active_models(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("rule:view")),
):
    """当前启用模型：{general, special}，缺失为 null。"""
    return ok(rule_service.active_models(db))
