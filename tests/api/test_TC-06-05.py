r"""TC-06-05 重复未完成任务（API）：事件已有未完成任务时拒绝人工指派。

前置：动态选一条 pending_dispatch 且无未完成任务的事件 E，用 SQL 预置 1 条 pending_accept 测试任务。
校验 POST /api/v1/tasks 返回 409 / 40901「该事件已存在未完成任务」/ data=null，
事件保持 pending_dispatch、该事件任务仍 1 条，disposal_task / task_progress / system_log / event_review
总数与最大 id 不变；收尾删除预置任务行。

断言来源：openspec/specs/task-dispatch/spec.md「人工指派任务 / 事件已有未完成任务时拒绝指派」、
docs/04 §6、docs/05 §2、tests/CASES.md TC-06-05。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-06-05.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-06-05_{RUN_TS}.md"

SEED_TASK_NO = f"TK-TC0605-{RUN_TS}"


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
            f"# TC-06-05 执行报告（API） {RUN_TS}",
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


def _get(d, *keys, default=None):
    cur = d
    for k in keys:
        if not isinstance(cur, dict) or k not in cur:
            return default
        cur = cur[k]
    return cur


def test_TC_06_05_duplicate_unfinished_task():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-06-05.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    seed_id = None
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)

        # ---- 登录 admin 与 post-gate ----
        resp_ad = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        body_ad = resp_ad.json() if resp_ad.content else {}
        token_ad = _get(body_ad, "data", "token")
        user_ad = _get(body_ad, "data", "user", default={}) or {}
        headers_ad = {"Authorization": f"Bearer {token_ad}"}

        resp_pg = client.post("/auth/login", json={"username": "post-gate", "password": "Post@123"})
        body_pg = resp_pg.json() if resp_pg.content else {}
        user_pg = _get(body_pg, "data", "user", default={}) or {}
        rec.note(
            "登录结果",
            f"- admin：HTTP {resp_ad.status_code} code={body_ad.get('code')} user=`{json.dumps(user_ad, ensure_ascii=False)}`\n"
            f"- post-gate：HTTP {resp_pg.status_code} code={body_pg.get('code')} user=`{json.dumps(user_pg, ensure_ascii=False)}`",
        )
        if not rec.check(
            "admin 登录 HTTP 200 / code == 0 / token 非空 / accountType=personal / staffId=null / permissions 含 task:dispatch",
            resp_ad.status_code == 200
            and body_ad.get("code") == 0
            and isinstance(token_ad, str)
            and bool(token_ad)
            and user_ad.get("accountType") == "personal"
            and user_ad.get("staffId") is None
            and "task:dispatch" in (user_ad.get("permissions") or []),
            f"status={resp_ad.status_code} user={user_ad}",
        ):
            return
        rec.check(
            "post-gate 登录 HTTP 200 / code == 0 / id=7 / accountType=post / permissions 含 task:handle",
            resp_pg.status_code == 200
            and body_pg.get("code") == 0
            and user_pg.get("id") == 7
            and user_pg.get("accountType") == "post"
            and "task:handle" in (user_pg.get("permissions") or []),
            f"status={resp_pg.status_code} user={user_pg}",
        )

        # ---- 动态选取 pending_dispatch 且无未完成任务的事件 E ----
        with conn.cursor() as cur:
            unfinished = "('pending_accept','processing','pending_recheck')"
            cur.execute(
                "SELECT e.id, e.event_no, e.status, e.camera_id FROM event e "
                "WHERE e.id=%s AND e.status='pending_dispatch' "
                f"AND NOT EXISTS (SELECT 1 FROM disposal_task t WHERE t.event_id=e.id AND t.status IN {unfinished})",
                (176,),
            )
            target = cur.fetchone()
            if target is None:
                cur.execute(
                    "SELECT e.id, e.event_no, e.status, e.camera_id FROM event e "
                    "WHERE e.status='pending_dispatch' "
                    f"AND NOT EXISTS (SELECT 1 FROM disposal_task t WHERE t.event_id=e.id AND t.status IN {unfinished}) "
                    "ORDER BY e.id LIMIT 1"
                )
                target = cur.fetchone()
            if target is None:
                rec.check("前置：存在 pending_dispatch 且无未完成任务的事件 E", False, "无候选事件")
                return
            event_id = int(target["id"])
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task WHERE event_id=%s", (event_id,))
            tasks_before_seed = int(cur.fetchone()["c"])

        # ---- 预置 1 条未完成任务 ----
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO disposal_task (task_no, event_id, assigner_id, assignee_id, title, content, priority, deadline, status) "
                "VALUES (%s, %s, 1, 7, %s, %s, 'mid', DATE_ADD(NOW(), INTERVAL 30 MINUTE), 'pending_accept')",
                (SEED_TASK_NO, event_id, "TC-06-05 预置未完成任务", "用于验证重复人工指派被拒绝"),
            )
            seed_id = int(cur.lastrowid)
            cur.execute(
                "SELECT id, task_no, event_id, assigner_id, assignee_id, status, priority, deadline FROM disposal_task WHERE id=%s",
                (seed_id,),
            )
            seed_row = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task WHERE event_id=%s", (event_id,))
            tasks_after_seed = int(cur.fetchone()["c"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM disposal_task")
            r = cur.fetchone()
            task_count_before, task_max_before = int(r["c"]), int(r["m"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM task_progress")
            r = cur.fetchone()
            progress_count_before, progress_max_before = int(r["c"]), int(r["m"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
            r = cur.fetchone()
            log_count_before, log_max_before = int(r["c"]), int(r["m"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM event_review")
            r = cur.fetchone()
            review_count_before, review_max_before = int(r["c"]), int(r["m"])
        rec.note(
            "前置：事件 E 与预置任务",
            f"- 事件 E：`{json.dumps(target, ensure_ascii=False, default=str)}`；预置前任务行数={tasks_before_seed}\n"
            f"- 预置任务：`{json.dumps(seed_row, ensure_ascii=False, default=str)}`；预置后该事件任务行数={tasks_after_seed}\n"
            f"- 请求前全局基准：disposal_task={task_count_before}/{task_max_before} "
            f"task_progress={progress_count_before}/{progress_max_before} "
            f"system_log={log_count_before}/{log_max_before} event_review={review_count_before}/{review_max_before}",
        )
        rec.check(
            f"前置：事件 {event_id}（{target['event_no']}）为 pending_dispatch 且预置前无任务；预置任务 id={seed_id} status=pending_accept 归属该事件",
            target["status"] == "pending_dispatch"
            and tasks_before_seed == 0
            and seed_row is not None
            and seed_row["event_id"] == event_id
            and seed_row["status"] == "pending_accept"
            and tasks_after_seed == 1,
            f"target={target} seed={seed_row} before={tasks_before_seed} after={tasks_after_seed}",
        )
        rec.note("实际命中事件", f"- E={event_id}（{target['event_no']}）")

        # ---- 人工指派请求 ----
        req_body = {"eventId": event_id, "assigneeId": 7}
        resp = client.post("/tasks", json=req_body, headers=headers_ad)
        body = resp.json() if resp.content else {}
        rec.note(
            "人工指派请求与响应",
            f"- 请求：`POST {BASE}/tasks` body=`{json.dumps(req_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp.status_code}\n```json\n{json.dumps(body, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "HTTP 409 / code == 40901 / message == 该事件已存在未完成任务 / data == null",
            resp.status_code == 409
            and body.get("code") == 40901
            and body.get("message") == "该事件已存在未完成任务"
            and body.get("data") is None,
            f"status={resp.status_code} body={resp.text[:400]}",
        )

        # ---- 事件详情 ----
        ev_resp = client.get(f"/events/{event_id}", headers=headers_ad)
        ev_json = ev_resp.json() if ev_resp.content else {}
        ev_data = ev_json.get("data") or {}
        rec.note(
            "事件详情",
            f"- GET /events/{event_id}：HTTP {ev_resp.status_code} status={ev_data.get('status')}",
        )
        rec.check(
            f"GET /events/{event_id}：HTTP 200 / code == 0 / data.status == pending_dispatch",
            ev_resp.status_code == 200 and ev_json.get("code") == 0 and ev_data.get("status") == "pending_dispatch",
            f"status={ev_resp.status_code} data_status={ev_data.get('status')}",
        )

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute("SELECT id, status FROM event WHERE id=%s", (event_id,))
            event_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task WHERE event_id=%s", (event_id,))
            tasks_after_req = int(cur.fetchone()["c"])
            cur.execute("SELECT id, status FROM disposal_task WHERE event_id=%s ORDER BY id", (event_id,))
            event_tasks_after = cur.fetchall()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM disposal_task")
            task_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM task_progress")
            progress_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
            log_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM event_review")
            review_after = cur.fetchone()
        rec.note(
            "数据库结果",
            f"- 事件 {event_id}：`{json.dumps(event_after, ensure_ascii=False, default=str)}`\n"
            f"- 该事件任务行数：{tasks_after_seed} → {tasks_after_req}（行：`{json.dumps(event_tasks_after, ensure_ascii=False, default=str)}`）\n"
            f"- 全局：disposal_task {task_count_before}/{task_max_before} → {task_after}；"
            f"task_progress {progress_count_before}/{progress_max_before} → {progress_after}；"
            f"system_log {log_count_before}/{log_max_before} → {log_after}；"
            f"event_review {review_count_before}/{review_max_before} → {review_after}",
        )
        rec.check(
            f"库：事件 {event_id} 保持 pending_dispatch",
            event_after is not None and event_after["status"] == "pending_dispatch",
            f"event_after={event_after}",
        )
        rec.check(
            "库：该事件 disposal_task 行数仍为 1（未新增第 2 条）",
            tasks_after_req == 1 and len(event_tasks_after) == 1 and int(event_tasks_after[0]["id"]) == seed_id,
            f"after={tasks_after_req} rows={event_tasks_after}",
        )
        rec.check(
            "库：disposal_task 总数与最大 id 不变",
            int(task_after["c"]) == task_count_before and int(task_after["m"]) == task_max_before,
            f"before={task_count_before}/{task_max_before} after={task_after}",
        )
        rec.check(
            "库：task_progress 总数与最大 id 不变",
            int(progress_after["c"]) == progress_count_before and int(progress_after["m"]) == progress_max_before,
            f"before={progress_count_before}/{progress_max_before} after={progress_after}",
        )
        rec.check(
            "库：system_log 总数与最大 id 不变",
            int(log_after["c"]) == log_count_before and int(log_after["m"]) == log_max_before,
            f"before={log_count_before}/{log_max_before} after={log_after}",
        )
        rec.check(
            "库：event_review 总数与最大 id 不变",
            int(review_after["c"]) == review_count_before and int(review_after["m"]) == review_max_before,
            f"before={review_count_before}/{review_max_before} after={review_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None and seed_id is not None:
            try:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM disposal_task WHERE id=%s", (seed_id,))
            except Exception:
                pass
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-06-05 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
