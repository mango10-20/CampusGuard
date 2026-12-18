"""算法服务内部路由（/api/v1/infer/*）：共享令牌 + 本机/私网来源限制，非 JWT。"""

import hmac
import ipaddress

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.exceptions import AppError
from app.core.responses import ok
from app.schemas.detection_tasks import FinishTaskIn
from app.schemas.infer import HeartbeatIn, InferEventIn
from app.services import detection_tasks as detection_tasks_service
from app.services import infer as infer_service

router = APIRouter(tags=["infer"])


def is_local_or_private(host: str | None) -> bool:
    """仅本机回环、私网、链路本地地址允许调用内部接口。"""
    if not host:
        return False
    try:
        ip = ipaddress.ip_address(host.strip())
    except ValueError:
        return False
    return bool(ip.is_loopback or ip.is_private or ip.is_link_local)


def require_internal(request: Request) -> None:
    """内部调用鉴权：先校验来源，再比较 X-Internal-Token；不读取 JWT。"""
    host = request.client.host if request.client else None
    if not is_local_or_private(host):
        raise AppError(40301, "仅允许本机或内网调用", 403)
    token = request.headers.get("X-Internal-Token")
    expected = settings.internal_token
    if not token or not hmac.compare_digest(token, expected):
        raise AppError(40101, "内部调用凭据无效", 401)


@router.get("/infer/health")
def infer_health(
    _internal=Depends(require_internal),
    db: Session = Depends(get_db),
):
    """健康检查：返回 status=up、cameras 数量与可选 gpu 名称，不写库。"""
    return ok(infer_service.health(db))


@router.post("/infer/events")
def infer_events(
    payload: InferEventIn,
    _internal=Depends(require_internal),
    db: Session = Depends(get_db),
):
    """算法事件上报：open/update/close 幂等落库，不改变事件人工状态。"""
    return ok(infer_service.ingest_event(db, payload))


@router.get("/infer/config")
def infer_config(
    _internal=Depends(require_internal),
    db: Session = Depends(get_db),
):
    """配置导出：供算法服务启动时拉取，沿用内部鉴权，不写库、不含凭据。"""
    return ok(infer_service.export_config(db))


@router.post("/infer/heartbeat")
def infer_heartbeat(
    payload: HeartbeatIn,
    _internal=Depends(require_internal),
    db: Session = Depends(get_db),
):
    """摄像头心跳：只更新 status 与 last_heartbeat，不写日志。"""
    return ok(infer_service.record_heartbeat(db, payload))


@router.get("/infer/tasks/next")
def infer_task_next(
    _internal=Depends(require_internal),
    db: Session = Depends(get_db),
):
    """领取一条 queued 检测任务；空队列返回 data=null，不写库。"""
    return ok(detection_tasks_service.claim_next_task(db))


@router.post("/infer/tasks/{task_id}/finish")
def infer_task_finish(
    task_id: int,
    payload: FinishTaskIn,
    _internal=Depends(require_internal),
    db: Session = Depends(get_db),
):
    """检测任务完成回执：写 eventCount，无命中也置 done。"""
    return ok(detection_tasks_service.finish_task(db, task_id, payload.event_count, payload.error_message))
