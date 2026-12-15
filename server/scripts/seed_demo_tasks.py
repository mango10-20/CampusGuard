"""生成演示用的处置任务样例与待派发事件（在 seed_demo_events.py 之后运行）。

用法（在 server/ 目录下）：python scripts/seed_demo_tasks.py
幂等：事件编号固定为 AL-{当日}-9007 与 AL-{当日}-9101..9104，任务编号固定为 TK-{当日}-9001..9004，
已存在则跳过；截图写入仓库根 static/snapshots/（该目录不进 Git）。
不修改 seed_demo_events.py 生成的 6 条待复核事件，不生成 cancelled 任务（取消动作 docs 尚未定义）。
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

# 样例定义：event_seq 事件编号尾号；task.seq 任务编号尾号；*_ago 为距当前时间的分钟数
# progress 元组：(action, from_status, to_status, operator_username, staff_id, content, ago_minutes)
SAMPLE_EVENTS = [
    {
        "event_seq": 9007,
        "camera": "CAM-06",
        "event_type": "illegal_park",
        "level": "high",
        "duration": 186,
        "confidence": 0.634,
        "status": "pending_dispatch",
        "started_ago": 40,
        "initial_review": {"note": "复核有效，待管理员人工指派", "reviewed_ago": 38},
    },
    {
        "event_seq": 9101,
        "camera": "CAM-01",
        "event_type": "fire",
        "level": "high",
        "duration": 12,
        "confidence": 0.823,
        "status": "pending_accept",
        "started_ago": 64,
        "initial_review": {"note": "复核有效，系统按区域自动派发", "reviewed_ago": 61},
        "task": {
            "seq": 9001,
            "assignee": "post-teach",
            "priority": "high",
            "status": "pending_accept",
            "created_ago": 60,
            "handler_staff_id": None,
            "progress": [
                ("create", None, "pending_accept", "admin", 1, "管理员人工指派", 60),
            ],
        },
    },
    {
        "event_seq": 9102,
        "camera": "CAM-02",
        "event_type": "smoke",
        "level": "high",
        "duration": 42,
        "confidence": 0.871,
        "status": "processing",
        "started_ago": 19,
        "initial_review": {"note": "复核有效，系统按区域自动派发", "reviewed_ago": 16},
        "task": {
            "seq": 9002,
            "assignee": "post-lab",
            "priority": "high",
            "status": "processing",
            "created_ago": 15,
            "accepted_ago": 12,
            "handler_staff_id": 2,
            "progress": [
                ("create", None, "pending_accept", "admin", 1, "复核有效，系统按区域自动派发", 15),
                ("accept", "pending_accept", "processing", "post-lab", 2, None, 12),
                ("note", "processing", "processing", "post-lab", 2, "已到达现场，正在排查烟雾来源", 8),
            ],
        },
    },
    {
        "event_seq": 9103,
        "camera": "CAM-03",
        "event_type": "fall",
        "level": "mid",
        "duration": 9,
        "confidence": 0.642,
        "status": "pending_recheck",
        "started_ago": 96,
        "initial_review": {"note": "复核有效，系统按区域自动派发", "reviewed_ago": 93},
        "task": {
            "seq": 9003,
            "assignee": "post-dorm",
            "priority": "mid",
            "status": "pending_recheck",
            "created_ago": 92,
            "accepted_ago": 88,
            "submitted_ago": 20,
            "handler_staff_id": 3,
            "progress": [
                ("create", None, "pending_accept", "admin", 1, "复核有效，系统按区域自动派发", 92),
                ("accept", "pending_accept", "processing", "post-dorm", 3, None, 88),
                ("submit", "processing", "pending_recheck", "post-dorm", 3, "提交处置反馈", 20),
            ],
            "feedback": {
                "content": "现场为一名学生滑倒，已扶起并确认无外伤，已放置警示牌提醒通行",
                "result": "已现场处置",
                "created_ago": 20,
            },
        },
    },
    {
        "event_seq": 9104,
        "camera": "CAM-04",
        "event_type": "smoke",
        "level": "low",
        "duration": 18,
        "confidence": 0.512,
        "status": "archived",
        "started_ago": 155,
        "initial_review": {"note": "复核有效，系统按区域自动派发", "reviewed_ago": 152},
        "task": {
            "seq": 9004,
            "assignee": "post-lib",
            "priority": "low",
            "status": "done",
            "created_ago": 150,
            "accepted_ago": 142,
            "submitted_ago": 100,
            "finished_ago": 90,
            "handler_staff_id": 4,
            "progress": [
                ("create", None, "pending_accept", "admin", 1, "复核有效，系统按区域自动派发", 150),
                ("accept", "pending_accept", "processing", "post-lib", 4, None, 142),
                ("submit", "processing", "pending_recheck", "post-lib", 4, "提交处置反馈", 100),
                ("complete", "pending_recheck", "done", "admin", 1, "现场处置到位，同意归档", 90),
            ],
            "feedback": {
                "content": "图书馆 1F 大厅发现无关人员滞留，已核实为走错楼栋的学生并劝离",
                "result": "已劝离并记录",
                "created_ago": 100,
            },
            "recheck": {"result": "pass", "note": "现场处置到位，同意归档", "reviewed_ago": 90},
        },
    },
]


def _svg_content(camera_name: str, event_label: str, start_time: datetime) -> str:
    """生成 640x360 的占位截图（演示用，不含真实画面）。"""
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
    """写入演示事件/任务/进度/反馈/复查，返回 (新增事件编号, 新增任务编号, 跳过编号)。"""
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
        area_names = dict(session.execute(select(Area.id, Area.name)).all())
        existing_events = set(session.execute(select(Event.event_no)).scalars().all())
        existing_tasks = set(session.execute(select(DisposalTask.task_no)).scalars().all())

        for spec in SAMPLE_EVENTS:
            event_no = f"AL-{today}-{spec['event_seq']}"
            task_spec = spec.get("task")
            task_no = f"TK-{today}-{task_spec['seq']}" if task_spec else None
            if event_no in existing_events or (task_no and task_no in existing_tasks):
                skipped.append(task_no or event_no)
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

            # 复核记录（初始复核均有效；待派发事件注明待人工指派）
            initial = spec["initial_review"]
            session.add(
                EventReview(
                    event_id=event.id,
                    reviewer_id=admin.id,
                    staff_id=admin.staff_id,
                    review_type="initial",
                    result="valid",
                    note=initial["note"],
                    reviewed_at=now - timedelta(minutes=initial["reviewed_ago"]),
                )
            )

            if not task_spec:
                created_events.append(event_no)
                continue

            assignee = users.get(task_spec["assignee"])
            if assignee is None:
                raise SystemExit(
                    f"缺少账号 {task_spec['assignee']}，请先运行 scripts/init_data.py"
                )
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
