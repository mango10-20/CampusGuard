r"""TC-11-11 取消处理中任务（API）：admin 取消 processing 任务 68 并填原因：
任务转 cancelled、事件 178 回 pending_dispatch，返回 6 字段，详情/列表/日志/进度符合规格；
收尾恢复任务与事件状态并清理本次进度与日志。

断言来源：openspec/specs/task-cancel/spec.md「取消任务端点与权限」「取消状态转移与事件联动 / 处理中任务取消」、
docs/course/测试用例表.md TC-11-11、tests/CASES.md TC-11-11。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-11-11.py -q
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx
import pymysql

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://127.0.0.1:8000/api/v1"
REPORT_DIR = ROOT / "tests" / "reports"
RUN_TS = datetime.now().strftime("%Y%m%d_%H%M%S")
REPORT_PATH = REPORT_DIR / f"run_TC-11-11_{RUN_TS}.md"
REASON = "现场情况变化，取消处理"
TASK_ID = 68
EVENT_ID = 178


def _db_config():
    env_file = ROOT / "server" / ".env"
    url = ""
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("DATABASE_URL="):
                url = line.split("=", 1)[1].strip()
                break
    if not url:
        url = "mysql+pymysql://root:campusguard@127.0.0.1:3306/campusguard?charset=utf8mb4"
    u = urlparse(url.replace("mysql+pymysql://", "http://", 1))
    return {
        "host": u.hostname or "127.0.0.1",
        "port": u.port or 3306,
        "user": u.username or "root",
        "password": u.password or "",
        "database": (u.path or "/campusguard").lstrip("/") or "campusguard",
        "charset": "utf8mb4",
    }


class Recorder:
    def __init__(self):
        self.rows = []
        self.notes = []
        self.passed = 0
        self.failed = 0

    def note(self, title, content):
        self.notes.append((title, content))

    def check(self, name, cond, detail=""):
        ok = bool(cond)
        if ok:
            self.passed += 1
            print(f"PASS {name}")
        else:
            self.failed += 1
            print(f"FAIL {name} {detail}")
        self.rows.append((name, "PASS" if ok else "FAIL", detail))
        return ok

    def write(self, command, started, ended):
        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        lines = [
            f"# TC-11-11 执行报告（API） {RUN_TS}",
            "",
            f"- 命令：`{command}`",
            f"- 开始时间：{started}",
            f"- 结束时间：{ended}",
            f"- 结果：{self.passed} PASS / {self.failed} FAIL",
            "",
        ]
        for title, content in self.notes:
            lines.append(f"## {title}")
            lines.append("")
            lines.append(content)
            lines.append("")
        lines.append("## 断言明细")
        lines.append("")
        lines.append("| # | 断言 | 结果 | 详情 |")
        lines.append("|---|---|---|---|")
        for i, (name, res, detail) in enumerate(self.rows, 1):
            d = str(detail).replace("|", "\\|").replace("\n", " ")
            lines.append(f"| {i} | {name} | {res} | {d} |")
        lines.append("")
        REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


def _log_detail(raw):
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8", errors="replace")
    if isinstance(raw, str):
        try:
            return json.loads(raw) or {}
        except Exception:
            return {}
    return raw or {}


def _count_max(cur, table):
    cur.execute(f"SELECT COUNT(*) AS c FROM {table}")
    c = cur.fetchone()["c"]
    cur.execute(f"SELECT COALESCE(MAX(id),0) AS m FROM {table}")
    m = cur.fetchone()["m"]
    return c, m


def test_TC_11_11_cancel_processing_task():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D://software//Anaconda3//envs//cg-api//python.exe -m pytest tests//api//test_TC-11-11.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    changed = False
    task_before = None
    event_before = None
    task_id = 0
    event_id = 0
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        # 动态选取 processing 任务：单独运行命中任务 68/事件 178；
        # run_all 顺序中 68 已被 TC-11-06 置为 pending_recheck，则命中前序遗留的 processing 任务（135/176）。
        with conn.cursor() as cur:
            cur.execute(
                "SELECT t.id AS task_id, t.task_no, t.event_id, t.assignee_id, t.assigner_id, t.status, "
                "t.handler_staff_id, t.accepted_at, t.started_at, t.submitted_at, t.finished_at, t.deadline, "
                "t.updated_at, t.content, t.title, t.priority, t.created_at, st.name AS handler_staff_name "
                "FROM disposal_task t JOIN event e ON e.id=t.event_id "
                "LEFT JOIN staff st ON st.id=t.handler_staff_id "
                "WHERE t.status='processing' AND e.status='processing' "
                "ORDER BY t.id LIMIT 1"
            )
            task_before = cur.fetchone()
            if task_before is None:
                rec.check("前置：存在 processing 任务及其 processing 事件", False, "无候选任务")
                return
            task_id = int(task_before["task_id"])
            event_id = int(task_before["event_id"])
            cur.execute("SELECT id, status FROM event WHERE id=%s", (event_id,))
            event_before = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task")
            task_count_base = cur.fetchone()["c"]
            prog_base = _count_max(cur, "task_progress")
            log_base = _count_max(cur, "system_log")
            rev_base = _count_max(cur, "event_review")
            fb_base = _count_max(cur, "disposal_feedback")

        login = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        login_json = login.json() if login.content else {}
        token = (login_json.get("data") or {}).get("token") or ""
        headers = {"Authorization": f"Bearer {token}"}
        rec.note(
            "前置：动态选取任务与 admin 登录、基线快照",
            f"- 任务：`{json.dumps(task_before, ensure_ascii=False, default=str)}`\n"
            f"- 事件 {event_id}：{event_before}\n"
            f"- 登录 HTTP {login.status_code} / code={login_json.get('code')} / token 非空={bool(token)}\n"
            f"- 计数与最大 id：disposal_task={task_count_base} / task_progress={prog_base} / system_log={log_base} / event_review={rev_base} / disposal_feedback={fb_base}",
        )
        ok_pre = rec.check(
            f"前置：admin 登录成功；任务 {task_id}（{task_before['task_no']}）processing（handler_staff_id={task_before['handler_staff_id']}、accepted_at 非空、finished_at NULL）；事件 {event_id} processing",
            login.status_code == 200 and login_json.get("code") == 0 and bool(token)
            and task_before["status"] == "processing"
            and task_before["handler_staff_id"] is not None
            and task_before["accepted_at"] is not None
            and task_before["finished_at"] is None
            and event_before["status"] == "processing",
            f"login={login.status_code} task={task_before} event={event_before}",
        )
        if not ok_pre:
            return

        # ① 取消
        r1 = client.post(f"/tasks/{task_id}/cancel", json={"reason": REASON}, headers=headers)
        j1 = r1.json() if r1.content else {}
        d1 = j1.get("data") or {}
        changed = r1.status_code == 200 and j1.get("code") == 0
        rec.note(
            f"① POST /tasks/{task_id}/cancel",
            f"- HTTP {r1.status_code} / code={j1.get('code')} / message={j1.get('message')} / data={d1}",
        )
        expected_data = {
            "taskId": task_id,
            "taskNo": task_before["task_no"],
            "status": "cancelled",
            "eventId": event_id,
            "eventStatus": "pending_dispatch",
            "reason": REASON,
        }
        rec.check(
            f"① HTTP 200 / code=0 / message=ok / data 恰 6 键且值正确（taskId={task_id}、taskNo={task_before['task_no']}、status=cancelled、eventId={event_id}、eventStatus=pending_dispatch、reason 原样）",
            r1.status_code == 200
            and j1.get("code") == 0
            and j1.get("message") == "ok"
            and set(d1.keys()) == set(expected_data.keys())
            and d1 == expected_data,
            f"status={r1.status_code} body={r1.text[:400]}",
        )

        expected_accepted_at = task_before["accepted_at"].strftime("%Y-%m-%dT%H:%M:%S") + "+08:00"

        # ② 任务详情
        r2 = client.get(f"/tasks/{task_id}", headers=headers)
        j2 = r2.json() if r2.content else {}
        d2 = j2.get("data") or {}
        progress2 = d2.get("progress") or []
        last_progress = progress2[-1] if progress2 else {}
        rec.note(
            f"② GET /tasks/{task_id}",
            f"- HTTP {r2.status_code} / code={j2.get('code')} / status={d2.get('status')} / statusLabel={d2.get('statusLabel')} / "
            f"overdue={d2.get('overdue')} / acceptedAt={d2.get('acceptedAt')} / handlerStaffName={d2.get('handlerStaffName')} / "
            f"eventStatus={(d2.get('event') or {}).get('eventStatus')} / 末条进度={last_progress}",
        )
        rec.check(
            f"② 详情：status=cancelled / statusLabel=已取消 / overdue=false / acceptedAt={expected_accepted_at} / handlerStaffName={task_before['handler_staff_name']} / 事件 pending_dispatch",
            r2.status_code == 200
            and j2.get("code") == 0
            and d2.get("status") == "cancelled"
            and d2.get("statusLabel") == "已取消"
            and d2.get("overdue") is False
            and d2.get("acceptedAt") == expected_accepted_at
            and d2.get("handlerStaffName") == task_before["handler_staff_name"]
            and (d2.get("event") or {}).get("eventStatus") == "pending_dispatch",
            f"status={r2.status_code} body={r2.text[:500]}",
        )
        rec.check(
            "② 详情末条进度：action=cancel / actionLabel=取消任务 / content=原因 / fromStatus=processing / toStatus=cancelled",
            last_progress.get("action") == "cancel"
            and last_progress.get("actionLabel") == "取消任务"
            and last_progress.get("content") == REASON
            and last_progress.get("fromStatus") == "processing"
            and last_progress.get("toStatus") == "cancelled",
            f"last_progress={last_progress}",
        )

        # ③ 列表 status=cancelled
        r3 = client.get("/tasks", params={"status": "cancelled"}, headers=headers)
        j3 = r3.json() if r3.content else {}
        items3 = (j3.get("data") or {}).get("items") or []
        cancelled_ids = [it.get("id") for it in items3]
        rec.note(
            "③ GET /tasks?status=cancelled",
            f"- HTTP {r3.status_code} / code={j3.get('code')} / total={(j3.get('data') or {}).get('total')} / ids={cancelled_ids}",
        )
        rec.check(
            f"③ 列表 HTTP 200 / code=0 且包含任务 {task_id}（status=cancelled）",
            r3.status_code == 200
            and j3.get("code") == 0
            and task_id in cancelled_ids
            and all(it.get("status") == "cancelled" for it in items3),
            f"status={r3.status_code} body={r3.text[:400]}",
        )

        # ---- DB 断言 ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, status, handler_staff_id, accepted_at, started_at, submitted_at, finished_at, deadline "
                "FROM disposal_task WHERE id=%s",
                (task_id,),
            )
            task_after = cur.fetchone()
            cur.execute("SELECT id, status FROM event WHERE id=%s", (event_id,))
            event_after = cur.fetchone()
            cur.execute(
                "SELECT id, task_id, action, from_status, to_status, content, operator_id, staff_id "
                "FROM task_progress WHERE id > %s ORDER BY id",
                (prog_base[1],),
            )
            new_progress = cur.fetchall()
            cur.execute(
                "SELECT id, module, action, target_type, target_id, user_id, success, detail "
                "FROM system_log WHERE id > %s ORDER BY id",
                (log_base[1],),
            )
            new_logs = cur.fetchall()
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task")
            task_count_after = cur.fetchone()["c"]
        rec.note(
            "数据库：取消后",
            f"- 任务 {task_id}：{task_after}\n- 事件 {event_id}：{event_after}\n"
            f"- 新增 task_progress {len(new_progress)} 行：{new_progress}\n"
            f"- 新增 system_log {len(new_logs)} 行：{new_logs}",
        )
        rec.check(
            f"DB：任务 {task_id} status=cancelled、handler_staff_id={task_before['handler_staff_id']}、accepted_at/started_at 原值不变、finished_at 仍 NULL；事件 {event_id} pending_dispatch",
            task_after["status"] == "cancelled"
            and task_after["handler_staff_id"] == task_before["handler_staff_id"]
            and task_after["accepted_at"].strftime("%Y-%m-%d %H:%M:%S")
            == task_before["accepted_at"].strftime("%Y-%m-%d %H:%M:%S")
            and task_after["started_at"].strftime("%Y-%m-%d %H:%M:%S")
            == task_before["started_at"].strftime("%Y-%m-%d %H:%M:%S")
            and task_after["finished_at"] is None
            and event_after["status"] == "pending_dispatch",
            f"task={task_after} event={event_after}",
        )
        rec.check(
            "DB：task_progress 新增 1 行 cancel（from_status=processing / to_status=cancelled / content=原因 / operator_id=1 / staff_id=NULL）",
            len(new_progress) == 1
            and new_progress[0]["task_id"] == task_id
            and new_progress[0]["action"] == "cancel"
            and new_progress[0]["from_status"] == "processing"
            and new_progress[0]["to_status"] == "cancelled"
            and new_progress[0]["content"] == REASON
            and new_progress[0]["operator_id"] == 1
            and new_progress[0]["staff_id"] is None,
            f"new_progress={new_progress}",
        )
        log_rows = [r for r in new_logs if r["action"] == "task.cancel"]
        detail = _log_detail(log_rows[0]["detail"]) if log_rows else {}
        rec.note("新增 task.cancel 日志 detail", f"`{detail}`")
        rec.check(
            f"DB：system_log 新增 1 行 task.cancel（module=task/target_type=task/target_id='{task_id}'/user_id=1/success=1）且 detail 含 fromStatus/toStatus/eventFromStatus/eventToStatus/reason/taskNo/eventId",
            len(new_logs) == 1
            and len(log_rows) == 1
            and log_rows[0]["module"] == "task"
            and log_rows[0]["target_type"] == "task"
            and log_rows[0]["target_id"] == str(task_id)
            and log_rows[0]["user_id"] == 1
            and log_rows[0]["success"] == 1
            and detail.get("fromStatus") == "processing"
            and detail.get("toStatus") == "cancelled"
            and detail.get("eventFromStatus") == "processing"
            and detail.get("eventToStatus") == "pending_dispatch"
            and detail.get("reason") == REASON
            and detail.get("taskNo") == task_before["task_no"]
            and detail.get("eventId") == event_id,
            f"new_logs={new_logs} detail={detail}",
        )
        # 其他表计数/最大 id 不变
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task")
            task_count_after = cur.fetchone()["c"]
            log_now = _count_max(cur, "system_log")
            prog_now = _count_max(cur, "task_progress")
            rev_now = _count_max(cur, "event_review")
            fb_now = _count_max(cur, "disposal_feedback")
        rec.check(
            "DB：disposal_task 总数不变、event_review/disposal_feedback 计数与最大 id 不变；task_progress/system_log 各 +1",
            task_count_after == task_count_base
            and rev_now == rev_base
            and fb_now == fb_base
            and prog_now[0] == prog_base[0] + 1 and prog_now[1] > prog_base[1]
            and log_now[0] == log_base[0] + 1 and log_now[1] > log_base[1],
            f"task={task_count_base}->{task_count_after} rev={rev_base}->{rev_now} fb={fb_base}->{fb_now} prog={prog_base}->{prog_now} log={log_base}->{log_now}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            try:
                if changed and task_before is not None and event_before is not None:
                    with conn.cursor() as cur:
                        cur.execute(
                            "UPDATE disposal_task SET status=%s, handler_staff_id=%s, accepted_at=%s, started_at=%s, "
                            "submitted_at=%s, finished_at=%s, deadline=%s WHERE id=%s",
                            (
                                task_before["status"],
                                task_before["handler_staff_id"],
                                task_before["accepted_at"],
                                task_before["started_at"],
                                task_before["submitted_at"],
                                task_before["finished_at"],
                                task_before["deadline"],
                                task_id,
                            ),
                        )
                        cur.execute("UPDATE event SET status=%s WHERE id=%s", (event_before["status"], event_id))
                        cur.execute("DELETE FROM task_progress WHERE id > %s", (prog_base[1],))
                        cur.execute("DELETE FROM system_log WHERE id > %s", (log_base[1],))
                        cur.execute(
                            "SELECT status, handler_staff_id, accepted_at, finished_at FROM disposal_task WHERE id=%s",
                            (task_id,),
                        )
                        restored_task = cur.fetchone()
                        cur.execute("SELECT status FROM event WHERE id=%s", (event_id,))
                        restored_event = cur.fetchone()
                        log_now = _count_max(cur, "system_log")
                        prog_now = _count_max(cur, "task_progress")
                    rec.check(
                        f"收尾：任务 {task_id} 状态恢复 {task_before['status']}、事件 {event_id} 恢复 {event_before['status']}、本次进度与日志已删除且计数恢复执行前",
                        restored_task["status"] == task_before["status"]
                        and restored_task["handler_staff_id"] == task_before["handler_staff_id"]
                        and restored_task["accepted_at"].strftime("%Y-%m-%d %H:%M:%S")
                        == task_before["accepted_at"].strftime("%Y-%m-%d %H:%M:%S")
                        and restored_task["finished_at"] is None
                        and restored_event["status"] == event_before["status"]
                        and log_now == log_base
                        and prog_now == prog_base,
                        f"task={restored_task} event={restored_event} log={log_now}/{log_base} prog={prog_now}/{prog_base}",
                    )
            except Exception:
                pass
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-11-11(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
