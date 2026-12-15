"""为演示事件/任务补写操作日志（在 seed_demo_events.py 与 seed_demo_tasks.py 之后运行）。

用法（在 server/ 目录下）：python scripts/seed_demo_logs.py
幂等：按 (module, action, target_type, target_id, created_at) 判重，已存在则跳过；
操作人按真实流程归属：复核/复查=admin，接单/进度/反馈=任务承接岗位账号，时间取对应记录时间。
"""

import sys
from datetime import datetime
from pathlib import Path

SERVER_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER_DIR))

from sqlalchemy import select  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.models.disposal_feedback import DisposalFeedback  # noqa: E402
from app.models.disposal_task import DisposalTask  # noqa: E402
from app.models.event import Event  # noqa: E402
from app.models.event_review import EventReview  # noqa: E402
from app.models.system_log import SystemLog  # noqa: E402
from app.models.task_progress import TaskProgress  # noqa: E402
from app.models.user import User  # noqa: E402


def seed() -> tuple[int, int]:
    """写入缺失的演示日志，返回 (新增条数, 跳过条数)。"""
    today = datetime.now().strftime("%Y%m%d")
    event_suffixes = [9007, 9101, 9102, 9103, 9104]
    task_suffixes = [9001, 9002, 9003, 9004]
    created = 0
    skipped = 0

    with SessionLocal() as session:
        admin = session.execute(select(User).where(User.username == "admin")).scalar_one_or_none()
        if admin is None:
            raise SystemExit("缺少 admin 账号，请先运行 scripts/init_data.py")

        events = {
            e.event_no: e
            for e in session.execute(
                select(Event).where(Event.event_no.in_([f"AL-{today}-{n}" for n in event_suffixes]))
            ).scalars().all()
        }
        missing_events = [n for n in event_suffixes if f"AL-{today}-{n}" not in events]
        if missing_events:
            raise SystemExit(
                "缺少演示事件 " + ", ".join(f"AL-{today}-{n}" for n in missing_events)
                + "，请先运行 scripts/seed_demo_events.py 与 scripts/seed_demo_tasks.py"
            )
        tasks = {
            t.task_no: t
            for t in session.execute(
                select(DisposalTask).where(DisposalTask.task_no.in_([f"TK-{today}-{n}" for n in task_suffixes]))
            ).scalars().all()
        }
        missing_tasks = [n for n in task_suffixes if f"TK-{today}-{n}" not in tasks]
        if missing_tasks:
            raise SystemExit(
                "缺少演示任务 " + ", ".join(f"TK-{today}-{n}" for n in missing_tasks)
                + "，请先运行 scripts/seed_demo_tasks.py"
            )

        # 任务 9001..9004 分别对应事件 9101..9104（按事件 id 关联）
        task_by_event_id = {
            events[f"AL-{today}-{9101 + i}"].id: tasks[f"TK-{today}-{9001 + i}"] for i in range(4)
        }

        rows: list[tuple] = []

        # 1) 事件复核日志（5 条：9007 待派发，9101–9104 自动派发）
        for suffix in event_suffixes:
            event = events[f"AL-{today}-{suffix}"]
            review = session.execute(
                select(EventReview)
                .where(EventReview.event_id == event.id, EventReview.review_type == "initial")
                .order_by(EventReview.id)
            ).scalars().first()
            created_at = review.reviewed_at if review else event.created_at
            if suffix == 9007:
                detail = {"fromStatus": "pending", "toStatus": "pending_dispatch", "result": "valid"}
            else:
                task = task_by_event_id.get(event.id)
                detail = {
                    "fromStatus": "pending",
                    "toStatus": "pending_accept",
                    "result": "valid",
                    "dispatch": {
                        "taskNo": task.task_no if task else None,
                        "assigneeId": task.assignee_id if task else None,
                    },
                }
            rows.append((admin.id, "event", "event.review", "event", str(event.id), detail, created_at))

        # 2) 接单日志（9002/9003/9004 三个任务）
        for suffix in (9002, 9003, 9004):
            task = tasks[f"TK-{today}-{suffix}"]
            accepted_at = task.accepted_at or task.created_at
            rows.append(
                (
                    task.assignee_id,
                    "task",
                    "task.accept",
                    "task",
                    str(task.id),
                    {
                        "fromStatus": "pending_accept",
                        "toStatus": "processing",
                        "handlerStaffId": task.handler_staff_id,
                    },
                    accepted_at,
                )
            )

        # 3) 追加进度日志（9002 有一条 note 进度备注）
        task_note = tasks[f"TK-{today}-9002"]
        note = session.execute(
            select(TaskProgress)
            .where(TaskProgress.task_id == task_note.id, TaskProgress.action == "note")
            .order_by(TaskProgress.id)
        ).scalars().first()
        if note is not None:
            rows.append(
                (
                    note.operator_id,
                    "task",
                    "task.progress",
                    "task",
                    str(task_note.id),
                    {"fromStatus": "processing", "toStatus": "processing"},
                    note.created_at,
                )
            )

        # 4) 提交反馈日志（9003/9004）
        for suffix in (9003, 9004):
            task = tasks[f"TK-{today}-{suffix}"]
            feedback = session.execute(
                select(DisposalFeedback).where(DisposalFeedback.task_id == task.id).order_by(DisposalFeedback.id)
            ).scalars().first()
            created_at = feedback.created_at if feedback else (task.submitted_at or task.updated_at)
            rows.append(
                (
                    feedback.submitter_id if feedback else task.assignee_id,
                    "task",
                    "task.feedback",
                    "task",
                    str(task.id),
                    {
                        "fromStatus": "processing",
                        "toStatus": "pending_recheck",
                        "feedbackId": feedback.id if feedback else None,
                    },
                    created_at,
                )
            )

        # 5) 复查日志（9004 复查通过）
        task_done = tasks[f"TK-{today}-9004"]
        recheck = session.execute(
            select(EventReview)
            .where(EventReview.event_id == task_done.event_id, EventReview.review_type == "recheck")
            .order_by(EventReview.id)
        ).scalars().first()
        if recheck is not None:
            rows.append(
                (
                    recheck.reviewer_id,
                    "task",
                    "task.recheck",
                    "task",
                    str(task_done.id),
                    {
                        "result": recheck.result,
                        "fromStatus": "pending_recheck",
                        "toStatus": "done",
                        "eventToStatus": "archived",
                        "reviewId": recheck.id,
                    },
                    recheck.reviewed_at,
                )
            )

        # 6) 幂等写入：同 (module, action, target_type, target_id, created_at) 已存在则跳过
        for user_id, module, action, target_type, target_id, detail, created_at in rows:
            exists = session.execute(
                select(SystemLog.id).where(
                    SystemLog.module == module,
                    SystemLog.action == action,
                    SystemLog.target_type == target_type,
                    SystemLog.target_id == target_id,
                    SystemLog.created_at == created_at,
                )
            ).first()
            if exists is not None:
                skipped += 1
                continue
            session.add(
                SystemLog(
                    user_id=user_id,
                    module=module,
                    action=action,
                    target_type=target_type,
                    target_id=target_id,
                    detail=detail,
                    ip="127.0.0.1",
                    success=1,
                    created_at=created_at,
                )
            )
            created += 1
        session.commit()
    return created, skipped


def main() -> None:
    created, skipped = seed()
    print(f"新增日志 {created} 条，已存在跳过 {skipped} 条")


if __name__ == "__main__":
    main()
