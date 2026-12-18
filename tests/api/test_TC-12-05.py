r"""TC-12-05 无权限复查（API）：岗位账号/未登录/非法 token 对 pending_recheck 任务提交 recheck。

校验 POST /api/v1/tasks/{T}/recheck：
- post-lab / post-gate / post-dorm（guard 角色无 task:recheck）→ 403 / 40301「无该操作权限」/ data=null
- 无 Authorization 或非法 token → 401 / 40101「未登录或登录已失效」/ data=null
- 每次拒绝后详情仍 pending_recheck / 待复查 / finishedAt=null / event.eventStatus=pending_recheck
- 任务、事件状态与字段不变，event_review / task_progress / system_log 总数与最大 id 不变

断言来源：openspec/specs/task-dispatch/spec.md「复查 / 无权限与未登录」、docs/04 §6、
tests/CASES.md TC-12-05。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-12-05.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-12-05_{RUN_TS}.md"

REQ_BODY = {"result": "pass", "note": "越权复查"}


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
            f"# TC-12-05 执行报告（API） {RUN_TS}",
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


def test_TC_12_05_unauthorized_recheck():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-12-05.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    temp_created = False
    temp_task_id = None
    temp_restore = {}
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)

        # ---- 登录 admin + 三个岗位账号 ----
        tokens = {}
        login_logs = []
        admin_ok = False
        guards_ok = {}
        for username, password in (
            ("admin", "Admin@123"),
            ("post-lab", "Post@123"),
            ("post-gate", "Post@123"),
            ("post-dorm", "Post@123"),
        ):
            resp = client.post("/auth/login", json={"username": username, "password": password})
            body = resp.json() if resp.content else {}
            token = _get(body, "data", "token")
            user_info = _get(body, "data", "user", default={}) or {}
            login_logs.append(
                f"- {username}：HTTP {resp.status_code} code={body.get('code')} "
                f"user=`{json.dumps(user_info, ensure_ascii=False)}`"
            )
            tokens[username] = token or ""
            if username == "admin":
                admin_ok = (
                    resp.status_code == 200
                    and body.get("code") == 0
                    and isinstance(token, str)
                    and bool(token)
                    and user_info.get("id") == 1
                    and user_info.get("accountType") == "personal"
                    and user_info.get("staffId") is None
                    and "task:recheck" in (user_info.get("permissions") or [])
                )
            else:
                expected_id = {"post-lab": 3, "post-gate": 7, "post-dorm": 4}[username]
                guards_ok[username] = (
                    resp.status_code == 200
                    and body.get("code") == 0
                    and isinstance(token, str)
                    and bool(token)
                    and user_info.get("id") == expected_id
                    and user_info.get("accountType") == "post"
                    and "task:recheck" not in (user_info.get("permissions") or [])
                )
        rec.note("登录结果", "\n".join(login_logs))
        if not rec.check(
            "admin 登录 HTTP 200 / code == 0 / id=1 / accountType=personal / staffId=null / permissions 含 task:recheck",
            admin_ok,
            f"admin={tokens.get('admin', '')[:20]}",
        ):
            return
        for username in ("post-lab", "post-gate", "post-dorm"):
            rec.check(
                f"{username} 登录 HTTP 200 / code == 0 / token 非空 / 岗位账号 / 权限不含 task:recheck",
                guards_ok[username],
                f"token={tokens.get(username, '')[:20]}",
            )
        headers_admin = {"Authorization": f"Bearer {tokens['admin']}"}

        # ---- 选取 pending_recheck 任务；若 run_all 顺序中无遗留则临时造数 ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT t.id AS task_id, t.task_no, t.status, t.finished_at, t.submitted_at, t.handler_staff_id, "
                "t.event_id, e.event_no, e.status AS event_status, u.id AS user_id, u.username "
                "FROM disposal_task t JOIN event e ON e.id = t.event_id "
                "JOIN user u ON u.id = t.assignee_id "
                "WHERE t.status='pending_recheck' AND e.status='pending_recheck' "
                "AND u.account_type='post' AND u.status=1 AND u.deleted_at IS NULL "
                "ORDER BY t.id LIMIT 1"
            )
            target = cur.fetchone()
            picked_mode = "existing"
            if target is None:
                cur.execute(
                    "SELECT t.id AS task_id, t.task_no, t.status, t.finished_at, t.submitted_at, t.handler_staff_id, "
                    "t.event_id, e.event_no, e.status AS event_status, u.id AS user_id, u.username "
                    "FROM disposal_task t JOIN event e ON e.id = t.event_id "
                    "JOIN user u ON u.id = t.assignee_id "
                    "WHERE t.status='processing' AND e.status='processing' "
                    "AND u.account_type='post' AND u.status=1 AND u.deleted_at IS NULL "
                    "ORDER BY t.id LIMIT 1"
                )
                base = cur.fetchone()
                if base is None:
                    rec.check("前置：存在 pending_recheck 任务，或可临时置为 pending_recheck 的 processing 任务", False, "无候选任务")
                    return
                temp_created = True
                temp_task_id = int(base["task_id"])
                temp_restore = {
                    "task_status": base["status"],
                    "task_submitted_at": base["submitted_at"],
                    "task_finished_at": base["finished_at"],
                    "event_status": base["event_status"],
                    "event_id": int(base["event_id"]),
                }
                cur.execute(
                    "UPDATE disposal_task SET status='pending_recheck' WHERE id=%s", (temp_task_id,)
                )
                cur.execute(
                    "UPDATE event SET status='pending_recheck' WHERE id=%s", (temp_restore["event_id"],)
                )
                cur.execute(
                    "SELECT t.id AS task_id, t.task_no, t.status, t.finished_at, t.submitted_at, t.handler_staff_id, "
                    "t.event_id, e.event_no, e.status AS event_status, u.id AS user_id, u.username "
                    "FROM disposal_task t JOIN event e ON e.id = t.event_id "
                    "JOIN user u ON u.id = t.assignee_id WHERE t.id=%s",
                    (temp_task_id,),
                )
                target = cur.fetchone()
                picked_mode = "temporary_sql"
        if target is None:
            rec.check("前置：选定 pending_recheck 任务 T", False, "target=None")
            return
        task_id = int(target["task_id"])
        event_id = int(target["event_id"])
        handler_staff_id = target["handler_staff_id"]
        submitted_at_before = target["submitted_at"]
        finished_at_before = target["finished_at"]
        rec.note(
            "前置：选定的任务 T 与基准",
            f"- 选取方式：{picked_mode}（existing=基线/前序遗留；temporary_sql=run_all 中无遗留，临时置为 pending_recheck，收尾恢复）\n"
            f"- 任务：`{json.dumps(target, ensure_ascii=False, default=str)}`",
        )
        rec.check(
            f"前置：任务 {task_id}（{target['task_no']}）与事件 {event_id}（{target['event_no']}）均为 pending_recheck、finished_at IS NULL",
            target["status"] == "pending_recheck"
            and target["event_status"] == "pending_recheck"
            and target["finished_at"] is None,
            f"target={target}",
        )
        if picked_mode == "existing":
            rec.check(
                "单独运行命中任务 69（TK-20261216-9003 / 事件 179 / post-dorm）",
                task_id == 69 and target["task_no"] == "TK-20261216-9003" and event_id == 179,
                f"target={target}",
            )
        else:
            rec.note(
                "run_all 顺序执行：临时造数说明",
                f"- 运行顺序中无前序遗留的 pending_recheck 任务，测试将任务 {task_id} 与事件 {event_id} 临时置为 pending_recheck，收尾恢复原状态。",
            )

        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM event_review")
            rv_row = cur.fetchone()
            review_count_before, review_max_before = int(rv_row["c"]), int(rv_row["m"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM task_progress")
            tp_row = cur.fetchone()
            progress_count_before, progress_max_before = int(tp_row["c"]), int(tp_row["m"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
            log_row = cur.fetchone()
            log_count_before, log_max_before = int(log_row["c"]), int(log_row["m"])
        rec.note(
            "执行前全局基准",
            f"- event_review={review_count_before}/{review_max_before} "
            f"task_progress={progress_count_before}/{progress_max_before} "
            f"system_log={log_count_before}/{log_max_before}",
        )

        # ---- 依次发起被拒绝的请求，并在每次拒绝后查详情 ----
        attempts = [
            ("post-lab", "岗位账号 post-lab", {"Authorization": f"Bearer {tokens['post-lab']}"}),
            ("post-gate", "岗位账号 post-gate", {"Authorization": f"Bearer {tokens['post-gate']}"}),
            ("post-dorm", "岗位账号 post-dorm", {"Authorization": f"Bearer {tokens['post-dorm']}"}),
            ("no_token", "不带 Authorization 头", {}),
            ("bad_token", "Bearer invalid.token.value", {"Authorization": "Bearer invalid.token.value"}),
        ]
        attempt_logs = []
        detail_logs = []
        for key, label, headers in attempts:
            resp = client.post(f"/tasks/{task_id}/recheck", json=REQ_BODY, headers=headers)
            body = resp.json() if resp.content else {}
            attempt_logs.append(
                f"- {label}：`POST {BASE}/tasks/{task_id}/recheck` body=`{json.dumps(REQ_BODY, ensure_ascii=False)}` "
                f"→ HTTP {resp.status_code} `{json.dumps(body, ensure_ascii=False)}`"
            )
            if key.startswith("post-"):
                rec.check(
                    f"{label}：HTTP 403 / code == 40301 / message == 无该操作权限 / data == null",
                    resp.status_code == 403
                    and body.get("code") == 40301
                    and body.get("message") == "无该操作权限"
                    and body.get("data") is None,
                    f"status={resp.status_code} body={resp.text[:400]}",
                )
            else:
                rec.check(
                    f"{label}：HTTP 401 / code == 40101 / message == 未登录或登录已失效 / data == null",
                    resp.status_code == 401
                    and body.get("code") == 40101
                    and body.get("message") == "未登录或登录已失效"
                    and body.get("data") is None,
                    f"status={resp.status_code} body={resp.text[:400]}",
                )
            d_resp = client.get(f"/tasks/{task_id}", headers=headers_admin)
            d_json = d_resp.json() if d_resp.content else {}
            d = d_json.get("data") or {}
            detail_logs.append(
                f"- 拒绝后 GET /tasks/{task_id}（{label} 之后）→ HTTP {d_resp.status_code} "
                f"status={d.get('status')} statusLabel={d.get('statusLabel')} finishedAt={d.get('finishedAt')} "
                f"eventEventStatus={_get(d, 'event', 'eventStatus')}"
            )
            rec.check(
                f"拒绝后详情（{label}）：HTTP 200 / code == 0 / status == pending_recheck / statusLabel == 待复查 / finishedAt == null / event.eventStatus == pending_recheck",
                d_resp.status_code == 200
                and d_json.get("code") == 0
                and d.get("status") == "pending_recheck"
                and d.get("statusLabel") == "待复查"
                and d.get("finishedAt") is None
                and _get(d, "event", "eventStatus") == "pending_recheck",
                f"status={d_resp.status_code} d={{status={d.get('status')}, statusLabel={d.get('statusLabel')}, finishedAt={d.get('finishedAt')}, event={d.get('event')}}}",
            )
        rec.note("五次被拒绝请求与响应", "\n".join(attempt_logs))
        rec.note("每次拒绝后的详情查询", "\n".join(detail_logs))

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, status, finished_at, submitted_at, handler_staff_id FROM disposal_task WHERE id=%s",
                (task_id,),
            )
            task_after = cur.fetchone()
            cur.execute("SELECT id, status FROM event WHERE id=%s", (event_id,))
            event_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM event_review")
            rv_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM task_progress")
            tp_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
            log_after = cur.fetchone()
        rec.note(
            "数据库结果",
            f"- 任务 {task_id}：`{json.dumps(task_after, ensure_ascii=False, default=str)}`（执行前 submitted_at={submitted_at_before}、finished_at={finished_at_before}、handler_staff_id={handler_staff_id}）\n"
            f"- 事件 {event_id}：`{json.dumps(event_after, ensure_ascii=False, default=str)}`\n"
            f"- 全局：event_review {review_count_before}/{review_max_before} → {rv_after}；"
            f"task_progress {progress_count_before}/{progress_max_before} → {tp_after}；"
            f"system_log {log_count_before}/{log_max_before} → {log_after}",
        )
        rec.check(
            "库：任务 T 保持 pending_recheck、finished_at 仍为 NULL、submitted_at 与 handler_staff_id 与执行前一致；事件 status 保持 pending_recheck",
            task_after is not None
            and task_after["status"] == "pending_recheck"
            and task_after["finished_at"] is None
            and task_after["submitted_at"] == submitted_at_before
            and task_after["handler_staff_id"] == handler_staff_id
            and event_after is not None
            and event_after["status"] == "pending_recheck",
            f"task_after={task_after} event_after={event_after}",
        )
        rec.check(
            "库：event_review 总数与最大 id 不变（无新增 recheck 行）",
            int(rv_after["c"]) == review_count_before and int(rv_after["m"]) == review_max_before,
            f"before={review_count_before}/{review_max_before} after={rv_after}",
        )
        rec.check(
            "库：task_progress 总数与最大 id 不变",
            int(tp_after["c"]) == progress_count_before and int(tp_after["m"]) == progress_max_before,
            f"before={progress_count_before}/{progress_max_before} after={tp_after}",
        )
        rec.check(
            "库：system_log 总数与最大 id 不变",
            int(log_after["c"]) == log_count_before and int(log_after["m"]) == log_max_before,
            f"before={log_count_before}/{log_max_before} after={log_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None and temp_created and temp_task_id is not None and temp_restore:
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE disposal_task SET status=%s, submitted_at=%s, finished_at=%s WHERE id=%s",
                        (
                            temp_restore["task_status"],
                            temp_restore["task_submitted_at"],
                            temp_restore["task_finished_at"],
                            temp_task_id,
                        ),
                    )
                    cur.execute(
                        "UPDATE event SET status=%s WHERE id=%s",
                        (temp_restore["event_status"], temp_restore["event_id"]),
                    )
            except Exception:
                pass
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-12-05 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
