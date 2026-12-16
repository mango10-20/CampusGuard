"""生成历史事件查询演示样例：1 条已归档 + 1 条误报归档事件与占位 SVG 截图。

用法（在 server/ 目录下）：python scripts/seed_demo_history.py
幂等：事件编号固定为 AL-{当日}-9201 / AL-{当日}-9202、任务编号 TK-{当日}-9005，
已存在则跳过；不写 system_log（历史查询日志由真实 /history 访问产生）。
"""

import io
import sys
from datetime import datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

# 让脚本能从 server/ 目录导入 app 包
SERVER_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER_DIR))

from sqlalchemy import select  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.models.area import Area  # noqa: E402
from app.models.camera import Camera  # noqa: E402
from app.models.detection_rule import DetectionRule  # noqa: E402
from app.models.disposal_feedback import DisposalFeedback  # noqa: E402
from app.models.disposal_task import DisposalTask  # noqa: E402
from app.models.event import Event  # noqa: E402
from app.models.event_media import EventMedia  # noqa: E402
from app.models.event_review import EventReview  # noqa: E402
from app.models.model_version import ModelVersion  # noqa: E402
from app.models.staff import Staff  # noqa: E402
from app.models.task_progress import TaskProgress  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services.events import (  # noqa: E402
    DEADLINE_MINUTES,
    EVENT_LABELS,
    TASK_CONTENT_TEMPLATES,
    _build_task_title,
)

STATIC_DIR = SERVER_DIR.parent / "static"
SNAPSHOT_DIR = STATIC_DIR / "snapshots"

# 两条历史样例：9201 走完复核→派发→处置→复查归档；9202 复核无效直接误报归档
SAMPLE_HISTORY = [
    {
        "event_seq": 9201,
        "camera": "CAM-02",
        "event_type": "fire",
        "level": "high",
        "duration": 16,
        "confidence": 0.804,
        "status": "archived",
        "started_ago": 260,
        "initial_review": {"result": "valid", "note": "复核有效，系统按区域自动派发", "reviewed_ago": 257},
        "task": {
            "seq": 9005,
            "assignee": "post-lab",
            "priority": "high",
            "status": "done",
            "created_ago": 256,
            "accepted_ago": 250,
            "submitted_ago": 200,
            "finished_ago": 180,
            "handler_staff_id": 2,
            "progress": [
                ("create", None, "pending_accept", "admin", 1, "复核有效，系统按区域自动派发", 256),
                ("accept", "pending_accept", "processing", "post-lab", 2, None, 250),
                ("submit", "processing", "pending_recheck", "post-lab", 2, "提交处置反馈", 200),
                ("complete", "pending_recheck", "done", "admin", 1, "现场处置到位，同意归档", 180),
            ],
            "feedback": {
                "content": "实验室通风橱附近发现焦糊味，已切断电源并通知后勤维修",
                "result": "已断电并通知维修",
                "created_ago": 200,
            },
            "recheck": {"result": "pass", "note": "现场处置到位，同意归档", "reviewed_ago": 178},
        },
    },
    {
        "event_seq": 9202,
        "camera": "CAM-03",
        "event_type": "fall",
        "level": "mid",
        "duration": 7,
        "confidence": 0.483,
        "status": "false_alarm",
        "started_ago": 330,
        "initial_review": {"result": "invalid", "note": "学生蹲下系鞋带，非跌倒", "reviewed_ago": 327},
    },
]


def _svg_content(camera_name: str, event_label: str, start_time: datetime) -> str:
    """生成 640x360 的占位截图（演示用，与既有种子 SVG 风格一致）。"""
    c1 = escape(camera_name)
    c2 = escape(event_label)
    c3 = escape(start_time.strftime("%Y-%m-%d %H:%M:%S"))
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360" viewBox="0 0 640 360">'
        '<rect width="640" height="360" fill="#0f2744"/>'
        '<rect x="16" y="16" width="608" height="328" fill="none" stroke="#3d6fa8" stroke-width="2" stroke-dasharray="8 6"/>'
        f'<text x="320" y="140" text-anchor="middle" fill="#ffffff" font-size="26" font-family="Microsoft YaHei">{c1}</text>'
        f'<text x="320" y="190" text-anchor="middle" fill="#ffb347" font-size="34" font-weight="bold" font-family="Microsoft YaHei">疑似「{c2}」</text>'
        f'<text x="320" y="238" text-anchor="middle" fill="#9fc0e8" font-size="16" font-family="Consolas">{c3}</text>'
        '<text x="320" y="322" text-anchor="middle" fill="#5f7fa5" font-size="13" font-family="Microsoft YaHei">CampusGuard 演示占位截图 · 非真实监控画面</text>'
        "</svg>"
    )


def seed() -> tuple[list[str], list[str], list[str]]:
    """写入历史事件样例与占位快照，返回 (新增事件编号, 新增任务编号, 跳过编号)。"""
    today = datetime.now().strftime("%Y%m%d")
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now().replace(microsecond=0)
    created_events: list[str] = []
    created_tasks: list[str] = []
    skipped: list[str] = []

    with SessionLocal() as session:
        cameras = {c.code: c for c in session.execute(select(Camera)).scalars().all()}
        users = {u.username: u for u in session.execute(select(User)).scalars().all()}
        admin = users.get("admin")
        if admin is None:
            raise SystemExit("缺少 admin 账号，请先运行 scripts/init_data.py")
        staff_ids = set(session.execute(select(Staff.id)).scalars().all())
        existing_events = set(session.execute(select(Event.event_no)).scalars().all())
        existing_tasks = set(session.execute(select(DisposalTask.task_no)).scalars().all())

        for spec in SAMPLE_HISTORY:
            event_no = f"AL-{today}-{spec['event_seq']}"
            task_spec = spec.get("task")
            task_no = f"TK-{today}-{task_spec['seq']}" if task_spec else None
            if event_no in existing_events or (task_no and task_no in existing_tasks):
                skipped.append(event_no)
                continue

            camera = cameras.get(spec["camera"])
            if camera is None:
                raise SystemExit(f"缺少摄像头 {spec['camera']}，请先执行 docs/schema.sql")
            rule = session.execute(
                select(DetectionRule)
                .where(
                    DetectionRule.camera_id == camera.id,
                    DetectionRule.event_type == spec["event_type"],
                    DetectionRule.enabled == 1,
                )
                .order_by(DetectionRule.id)
            ).scalars().first()
            if rule is None:
                raise SystemExit(f"摄像头 {spec['camera']} 缺少 {spec['event_type']} 规则，请先执行 docs/schema.sql")
            model = session.execute(
                select(ModelVersion)
                .where(ModelVersion.model_type == rule.model_type, ModelVersion.is_active == 1)
                .order_by(ModelVersion.id)
            ).scalars().first()

            start_time = now - timedelta(minutes=spec["started_ago"])
            snapshot_rel = f"snapshots/{event_no}.svg"
            svg = _svg_content(camera.name, EVENT_LABELS[spec["event_type"]], start_time)
            io.open(SNAPSHOT_DIR / f"{event_no}.svg", "w", encoding="utf-8", newline="\n").write(svg)

            event = Event(
                event_no=event_no,
                camera_id=camera.id,
                region_id=rule.region_id,
                rule_id=rule.id,
                model_version_id=model.id if model else None,
                target_id=None,
                event_type=spec["event_type"],
                event_level=spec["level"],
                start_time=start_time,
                end_time=start_time + timedelta(seconds=spec["duration"]),
                duration_sec=spec["duration"],
                confidence=spec["confidence"],
                status=spec["status"],
                snapshot_path=snapshot_rel,
            )
            session.add(event)
            session.flush()
            session.add(
                EventMedia(
                    event_id=event.id,
                    media_type="snapshot",
                    path=snapshot_rel,
                    offset_sec=0,
                    file_size=None,
                )
            )

            initial = spec["initial_review"]
            session.add(
                EventReview(
                    event_id=event.id,
                    reviewer_id=admin.id,
                    staff_id=admin.staff_id,
                    review_type="initial",
                    result=initial["result"],
                    note=initial["note"],
                    reviewed_at=now - timedelta(minutes=initial["reviewed_ago"]),
                )
            )

            if not task_spec:
                created_events.append(event_no)
                continue

            assignee = users.get(task_spec["assignee"])
            if assignee is None:
                raise SystemExit(f"缺少账号 {task_spec['assignee']}，请先运行 scripts/init_data.py")
            handler_staff_id = task_spec.get("handler_staff_id")
            if handler_staff_id is not None and handler_staff_id not in staff_ids:
                raise SystemExit(f"缺少人员 id={handler_staff_id}，请先执行 docs/schema.sql")

            created_at = now - timedelta(minutes=task_spec["created_ago"])
            area = session.get(Area, camera.area_id) if camera.area_id is not None else None
            accepted_at = (
                now - timedelta(minutes=task_spec["accepted_ago"]) if "accepted_ago" in task_spec else None
            )
            submitted_at = (
                now - timedelta(minutes=task_spec["submitted_ago"]) if "submitted_ago" in task_spec else None
            )
            finished_at = (
                now - timedelta(minutes=task_spec["finished_ago"]) if "finished_ago" in task_spec else None
            )
            task = DisposalTask(
                task_no=task_no,
                event_id=event.id,
                assigner_id=admin.id,
                assignee_id=assignee.id,
                handler_staff_id=handler_staff_id,
                title=_build_task_title(area, camera, spec["event_type"]),
                content=TASK_CONTENT_TEMPLATES.get(spec["event_type"], "请到现场核实情况并处置。"),
                priority=task_spec["priority"],
                deadline=created_at + timedelta(minutes=DEADLINE_MINUTES[task_spec["priority"]]),
                status=task_spec["status"],
                accepted_at=accepted_at,
                started_at=accepted_at,
                submitted_at=submitted_at,
                finished_at=finished_at,
                created_at=created_at,
            )
            session.add(task)
            session.flush()

            for action, from_status, to_status, operator_username, staff_id, content, ago in task_spec["progress"]:
                operator = users.get(operator_username)
                if operator is None:
                    raise SystemExit(f"缺少账号 {operator_username}，请先运行 scripts/init_data.py")
                session.add(
                    TaskProgress(
                        task_id=task.id,
                        operator_id=operator.id,
                        staff_id=staff_id,
                        action=action,
                        from_status=from_status,
                        to_status=to_status,
                        content=content,
                        created_at=now - timedelta(minutes=ago),
                    )
                )

            feedback_spec = task_spec.get("feedback")
            if feedback_spec:
                session.add(
                    DisposalFeedback(
                        task_id=task.id,
                        submitter_id=assignee.id,
                        staff_id=handler_staff_id,
                        content=feedback_spec["content"],
                        result=feedback_spec["result"],
                        media_paths=None,
                        created_at=now - timedelta(minutes=feedback_spec["created_ago"]),
                    )
                )

            recheck_spec = task_spec.get("recheck")
            if recheck_spec:
                session.add(
                    EventReview(
                        event_id=event.id,
                        reviewer_id=admin.id,
                        staff_id=admin.staff_id,
                        review_type="recheck",
                        result=recheck_spec["result"],
                        note=recheck_spec["note"],
                        reviewed_at=now - timedelta(minutes=recheck_spec["reviewed_ago"]),
                    )
                )

            created_events.append(event_no)
            created_tasks.append(task_no)

        session.commit()
    return created_events, created_tasks, skipped


def main() -> None:
    created_events, created_tasks, skipped = seed()
    print(f"新增事件 {len(created_events)} 条：{', '.join(created_events) or '-'}")
    print(f"新增任务 {len(created_tasks)} 条：{', '.join(created_tasks) or '-'}")
    print(f"已存在跳过 {len(skipped)} 条：{', '.join(skipped) or '-'}")
    print(f"占位截图目录：{SNAPSHOT_DIR}")


if __name__ == "__main__":
    main()
