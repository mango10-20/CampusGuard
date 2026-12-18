"""检测任务路由（上传视频、启动、查询）：JWT + camera:manage/camera:view，只做校验与调用。"""

from fastapi import APIRouter, Depends, File, Query, UploadFile
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_permissions
from app.core.responses import ok
from app.models.user import User
from app.services import detection_tasks as task_service

router = APIRouter(tags=["detection-tasks"])


@router.post("/cameras/{camera_id}/video")
async def upload_camera_video(
    camera_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("camera:manage")),
):
    """给摄像头上传本地视频：建 pending 任务，文件名由服务端生成。"""
    data = await file.read(task_service.MAX_VIDEO_BYTES + 1)
    return ok(task_service.upload_video(db, camera_id, file.filename, data))


@router.get("/detection-tasks")
def list_detection_tasks(
    camera_id: int | None = Query(default=None, alias="cameraId"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("camera:view")),
):
    """任务列表：可按 cameraId 过滤，创建时间倒序。"""
    return ok(task_service.list_tasks(db, camera_id=camera_id))


@router.get("/detection-tasks/{task_id}")
def get_detection_task(
    task_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("camera:view")),
):
    """单条任务详情。"""
    return ok(task_service.get_task(db, task_id))


@router.post("/detection-tasks/{task_id}/start")
def start_detection_task(
    task_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permissions("camera:manage")),
):
    """启动 pending 任务，置 queued 供算法领取。"""
    return ok(task_service.start_task(db, task_id))
