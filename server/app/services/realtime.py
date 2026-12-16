"""WebSocket 实时推送（docs/04 §9）：连接注册、线程安全广播、受众解析与超时扫描。"""

import asyncio
import contextlib
import logging
from datetime import datetime

from fastapi import WebSocket
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.security import decode_token
from app.models.camera import Camera
from app.models.disposal_task import DisposalTask
from app.models.event import Event
from app.models.role import Role
from app.models.user import User
from app.models.user_role import UserRole

logger = logging.getLogger("campusguard.realtime")

EVENT_TYPE_LABELS = {
    "fire": "明火",
    "smoke": "烟雾",
    "fall": "跌倒",
    "intrusion": "禁区入侵",
    "illegal_park": "违停",
    "fire_lane": "通道占用",
}
EVENT_STATUS_LABELS = {
    "pending": "待复核",
    "pending_dispatch": "待派发",
    "pending_accept": "待接收",
    "processing": "处理中",
    "pending_recheck": "待复查",
    "archived": "已归档",
    "false_alarm": "误报归档",
}
TASK_STATUS_LABELS = {
    "pending_accept": "待接收",
    "processing": "处理中",
    "pending_recheck": "待复查",
    "done": "已完成",
    "cancelled": "已取消",
}


def _to_local_iso(value: datetime | None) -> str | None:
    """DB naive 本地时间 -> 带时区 ISO 8601（与 events.to_local_iso 同口径，避免循环引用）。"""
    if value is None:
        return None
    return value.astimezone().isoformat(timespec="seconds")


class RealtimeHub:
    """单进程内存 WebSocket 连接表 + 线程安全发布队列 + 超时扫描任务。"""

    def __init__(self) -> None:
        self._connections: dict[int, set[WebSocket]] = {}
        self._locks: dict[WebSocket, asyncio.Lock] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue | None = None
        self._worker: asyncio.Task | None = None
        self._timeout_task: asyncio.Task | None = None

    async def start(self) -> None:
        if self._worker is not None and not self._worker.done():
            return
        self._loop = asyncio.get_running_loop()
        self._queue = asyncio.Queue(maxsize=1000)
        self._worker = asyncio.create_task(self._worker_loop(), name="ws-broadcast")
        self._timeout_task = asyncio.create_task(self._timeout_loop(), name="ws-timeout")
        logger.info("WebSocket 实时推送已启动，超时扫描间隔 %s 秒", settings.ws_timeout_scan_sec)

    async def stop(self) -> None:
        for task in (self._worker, self._timeout_task):
            if task is not None:
                task.cancel()
        for task in (self._worker, self._timeout_task):
            if task is not None:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        self._worker = None
        self._timeout_task = None
        self._queue = None
        self._loop = None
        for sockets in list(self._connections.values()):
            for websocket in list(sockets):
                with contextlib.suppress(Exception):
                    await websocket.close(code=1001)
        self._connections.clear()
        self._locks.clear()

    async def register(self, websocket: WebSocket, user_id: int) -> None:
        self._connections.setdefault(user_id, set()).add(websocket)
        self._locks[websocket] = asyncio.Lock()

    async def unregister(self, websocket: WebSocket, user_id: int | None = None) -> None:
        self._locks.pop(websocket, None)
        if user_id is not None:
            sockets = self._connections.get(user_id)
            if sockets is not None:
                sockets.discard(websocket)
                if not sockets:
                    self._connections.pop(user_id, None)
            return
        for uid in list(self._connections):
            sockets = self._connections[uid]
            sockets.discard(websocket)
            if not sockets:
                self._connections.pop(uid, None)

    async def _send_text(self, websocket: WebSocket, text: str) -> bool:
        lock = self._locks.get(websocket)
        try:
            if lock is not None:
                async with lock:
                    await websocket.send_text(text)
            else:
                await websocket.send_text(text)
            return True
        except Exception:
            return False

    async def send_text(self, websocket: WebSocket, text: str) -> bool:
        ok = await self._send_text(websocket, text)
        if not ok:
            await self.unregister(websocket)
        return ok

    async def send_envelope(self, websocket: WebSocket, payload: dict) -> bool:
        return await self.send_text_safe_json(websocket, payload)

    async def send_text_safe_json(self, websocket: WebSocket, payload: dict) -> bool:
        import json

        ok = await self._send_text(websocket, json.dumps(payload, ensure_ascii=False))
        if not ok:
            await self.unregister(websocket)
        return ok

    def publish(self, user_ids: list[int] | set[int], message_type: str, data: dict) -> None:
        """任意线程调用：把消息投递到后台 worker，失败只记日志不抛。"""
        recipients = {int(uid) for uid in (user_ids or []) if uid}
        if not recipients:
            return
        loop = self._loop
        queue = self._queue
        if loop is None or queue is None or loop.is_closed():
            return
        payload = {"type": message_type, "data": data, "ts": _to_local_iso(datetime.now())}
        try:
            loop.call_soon_threadsafe(queue.put_nowait, (recipients, payload))
        except Exception as exc:
            logger.warning("WebSocket 推送入队失败（%s）：%s", message_type, exc)

    async def _worker_loop(self) -> None:
        assert self._queue is not None
        while True:
            try:
                recipients, payload = await self._queue.get()
            except asyncio.CancelledError:
                raise
            for uid in list(recipients):
                for websocket in list(self._connections.get(uid, ())):
                    ok = await self.send_envelope(websocket, payload)
                    if not ok:
                        await self.unregister(websocket, uid)

    async def _timeout_loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(settings.ws_timeout_scan_sec)
                await asyncio.to_thread(scan_timeouts_once)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("WebSocket 超时扫描异常：%s", exc)


hub = RealtimeHub()


def authenticate_ws_token(token: str | None) -> int | None:
    """握手鉴权：JWT 有效且账号存在、未删除、启用才返回 user_id，否则 None。"""
    if not token:
        return None
    try:
        payload = decode_token(token)
        user_id = int(payload.get("sub"))
    except Exception:
        return None
    with SessionLocal() as db:
        user = db.get(User, user_id)
        if user is None or user.deleted_at is not None or user.status != 1:
            return None
        return user.id


def _active_users(db: Session) -> list[User]:
    return list(
        db.execute(select(User).where(User.status == 1, User.deleted_at.is_(None))).scalars().all()
    )


def _permissions_map(db: Session, user_ids: list[int]) -> dict[int, set[str]]:
    if not user_ids:
        return {}
    rows = db.execute(
        select(UserRole.user_id, Role.permissions)
        .join(Role, Role.id == UserRole.role_id)
        .where(UserRole.user_id.in_(user_ids))
    ).all()
    result: dict[int, set[str]] = {}
    for uid, permissions in rows:
        result.setdefault(uid, set()).update(permissions or [])
    return result


def _event_audience(db: Session, area_id: int | None) -> list[int]:
    users = _active_users(db)
    perms = _permissions_map(db, [u.id for u in users])
    recipients: list[int] = []
    for user in users:
        if "event:view" not in perms.get(user.id, set()):
            continue
        if user.account_type == "post" and (area_id is None or user.area_id != area_id):
            continue
        recipients.append(user.id)
    return recipients


def _task_dispatch_audience(db: Session) -> list[int]:
    users = _active_users(db)
    perms = _permissions_map(db, [u.id for u in users])
    return [u.id for u in users if "task:dispatch" in perms.get(u.id, set())]


def _active_ids(db: Session, ids: list[int]) -> list[int]:
    wanted = {int(i) for i in ids if i}
    if not wanted:
        return []
    rows = db.execute(
        select(User.id).where(User.id.in_(wanted), User.status == 1, User.deleted_at.is_(None))
    ).scalars().all()
    return list(rows)


def _camera_info(db: Session, event: Event) -> tuple[int | None, str | None]:
    camera = db.get(Camera, event.camera_id) if event.camera_id is not None else None
    if camera is None:
        return None, None
    return camera.area_id, camera.name


def publish_event_new(db: Session, event: Event) -> None:
    """event.new：仅新事件入库调用；按 event:view + 岗位区域推送。"""
    try:
        area_id, camera_name = _camera_info(db, event)
        data = {
            "eventId": event.id,
            "eventNo": event.event_no,
            "eventType": event.event_type,
            "eventLevel": event.event_level,
            "cameraName": camera_name,
            "startTime": _to_local_iso(event.start_time),
        }
        hub.publish(_event_audience(db, area_id), "event.new", data)
    except Exception as exc:
        logger.warning("推送 event.new 失败：%s", exc)


def publish_event_updated(db: Session, event: Event) -> None:
    """event.updated：事件状态转移后调用；按 event:view + 岗位区域推送。"""
    try:
        area_id, _camera_name = _camera_info(db, event)
        data = {
            "eventId": event.id,
            "eventNo": event.event_no,
            "status": event.status,
            "statusLabel": EVENT_STATUS_LABELS.get(event.status, event.status),
            "eventType": event.event_type,
            "eventLabel": EVENT_TYPE_LABELS.get(event.event_type, event.event_type),
        }
        hub.publish(_event_audience(db, area_id), "event.updated", data)
    except Exception as exc:
        logger.warning("推送 event.updated 失败：%s", exc)


def publish_task_assigned(db: Session, task: DisposalTask, event: Event) -> None:
    """task.assigned：只推给任务承接账号本人。"""
    try:
        data = {
            "taskId": task.id,
            "taskNo": task.task_no,
            "eventId": event.id,
            "eventNo": event.event_no,
            "title": task.title,
            "priority": task.priority,
            "deadline": _to_local_iso(task.deadline),
            "status": task.status,
            "statusLabel": TASK_STATUS_LABELS.get(task.status, task.status),
            "assigneeId": task.assignee_id,
        }
        hub.publish(_active_ids(db, [task.assignee_id]), "task.assigned", data)
    except Exception as exc:
        logger.warning("推送 task.assigned 失败：%s", exc)


def publish_task_unassigned(db: Session, event: Event, reason: str | None) -> None:
    """task.unassigned：自动派发失败时只推给具备 task:dispatch 的启用账号。"""
    try:
        _area_id, camera_name = _camera_info(db, event)
        data = {
            "eventId": event.id,
            "eventNo": event.event_no,
            "eventType": event.event_type,
            "eventLabel": EVENT_TYPE_LABELS.get(event.event_type, event.event_type),
            "cameraName": camera_name,
            "reason": reason,
        }
        hub.publish(_task_dispatch_audience(db), "task.unassigned", data)
    except Exception as exc:
        logger.warning("推送 task.unassigned 失败：%s", exc)


def publish_task_timeout(db: Session, task: DisposalTask, event: Event) -> None:
    """task.timeout：推给任务承接账号与具备 task:dispatch 的启用账号。"""
    try:
        data = {
            "taskId": task.id,
            "taskNo": task.task_no,
            "eventId": event.id,
            "eventNo": event.event_no,
            "title": task.title,
            "status": task.status,
            "statusLabel": TASK_STATUS_LABELS.get(task.status, task.status),
            "deadline": _to_local_iso(task.deadline),
            "assigneeId": task.assignee_id,
        }
        recipients = set(_active_ids(db, [task.assignee_id])) | set(_task_dispatch_audience(db))
        hub.publish(recipients, "task.timeout", data)
    except Exception as exc:
        logger.warning("推送 task.timeout 失败：%s", exc)


# 同任务同 deadline 在单进程内只推一次（重启后按当前超时任务重新计算一次）
_notified_timeouts: set[tuple[int, datetime]] = set()


def scan_timeouts_once() -> int:
    """扫描 pending_accept/processing 且 deadline < now 的任务并推一次 task.timeout；只读不写。"""
    now = datetime.now()
    sent = 0
    try:
        with SessionLocal() as db:
            rows = db.execute(
                select(DisposalTask).where(
                    DisposalTask.status.in_(("pending_accept", "processing")),
                    DisposalTask.deadline.is_not(None),
                    DisposalTask.deadline < now,
                )
            ).scalars().all()
            for task in rows:
                key = (task.id, task.deadline)
                if key in _notified_timeouts:
                    continue
                _notified_timeouts.add(key)
                event = db.get(Event, task.event_id)
                if event is None:
                    continue
                publish_task_timeout(db, task, event)
                sent += 1
    except Exception as exc:
        logger.warning("超时扫描失败：%s", exc)
    return sent
