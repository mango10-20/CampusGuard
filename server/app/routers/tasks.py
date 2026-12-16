"""任务路由（/api/v1/tasks*）：只做参数校验与调用，规则在 services。"""

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_permissions
from app.core.responses import ok
from app.models.user import User
from app.schemas.tasks import AcceptIn, CancelIn, CreateTaskIn, FeedbackIn, ProgressIn, RecheckIn
from app.services import tasks as task_service

router = APIRouter(tags=["tasks"])


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("/tasks")
def list_tasks(
    status: str | None = Query(default=None),
    assignee_id: int | None = Query(default=None, alias="assigneeId"),
    event_id: int | None = Query(default=None, alias="eventId"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("task:view")),
):
    """任务列表：按 status/assigneeId/eventId 筛选 + 分页（size 上限 100 在 service 内钳制）。"""
    data = task_service.list_tasks(
        db,
        current_user,
        status=status,
        assignee_id=assignee_id,
        event_id=event_id,
        page=page,
        size=size,
    )
    return ok(data)


@router.get("/tasks/{task_id}")
def get_task(
    task_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("task:view")),
):
    """任务详情：含 event 摘要、progress 与 feedbacks；岗位账号跨区域返回 40301。"""
    return ok(task_service.get_task(db, current_user, task_id))


@router.post("/tasks")
def assign_task(
    body: CreateTaskIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("task:dispatch")),
):
    """人工指派（T4）：仅待派发事件可调用。"""
    return ok(task_service.assign_task(db, current_user, body, _client_ip(request)))


@router.post("/tasks/{task_id}/accept")
def accept_task(
    task_id: int,
    body: AcceptIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("task:handle")),
):
    """接单（K1）：仅承接账号本人可操作。"""
    return ok(task_service.accept_task(db, current_user, task_id, body, _client_ip(request)))


@router.post("/tasks/{task_id}/progress")
def add_task_progress(
    task_id: int,
    body: ProgressIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("task:handle")),
):
    """追加进度备注（K3）：沿用任务已登记的实际处理人。"""
    return ok(task_service.add_progress(db, current_user, task_id, body, _client_ip(request)))


@router.post("/tasks/{task_id}/feedback/media")
async def upload_feedback_media(
    task_id: int,
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("task:handle")),
):
    """上传处置反馈附件（docs/04 §6）：单文件 multipart 字段 file，仅承接账号处理中可传。"""
    data = await file.read(task_service.MAX_FEEDBACK_BYTES + 1)
    return ok(task_service.save_feedback_media(db, current_user, task_id, data))


@router.post("/tasks/{task_id}/feedback")
def submit_task_feedback(
    task_id: int,
    body: FeedbackIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("task:handle")),
):
    """提交处置反馈（K4）：任务与事件转待复查。"""
    return ok(task_service.submit_feedback(db, current_user, task_id, body, _client_ip(request)))


@router.post("/tasks/{task_id}/recheck")
def recheck_task(
    task_id: int,
    body: RecheckIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("task:recheck")),
):
    """复查（K5/K6）：通过归档 / 退回处理中。"""
    return ok(task_service.recheck_task(db, current_user, task_id, body, _client_ip(request)))


@router.post("/tasks/{task_id}/cancel")
def cancel_task(
    task_id: int,
    body: CancelIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("task:dispatch")),
):
    """取消任务（K2/K7）：任务转已取消、事件退回待派发，原因必填。"""
    return ok(task_service.cancel_task(db, current_user, task_id, body, _client_ip(request)))
