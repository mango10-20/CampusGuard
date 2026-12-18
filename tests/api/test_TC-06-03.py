r"""TC-06-03 状态非待派发（API）：admin 对 pending / pending_accept / archived 事件人工指派。

校验 POST /api/v1/tasks 对非 pending_dispatch 事件均 409 / 40901「该事件不在待派发状态」，
data.status 为事件当前状态；三事件状态与 disposal_task 行数不变，
disposal_task / task_progress / system_log / event_review 总数与最大 id 不变。

断言来源：openspec/specs/task-dispatch/spec.md「人工指派任务 / 非待派发事件返回 40901」、
docs/04 §6、docs/05 §2、tests/CASES.md TC-06-03。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-06-03.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-06-03_{RUN_TS}.md"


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
            f"# TC-06-03 执行报告（API） {RUN_TS}",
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


def _pick_event(cur, preferred_id, status, no_task=False):
    cond = (
        "SELECT e.id, e.event_no, e.status, e.camera_id FROM event e "
        + ("LEFT JOIN disposal_task t ON t.event_id = e.id " if no_task else "")
        + "WHERE e.id=%s AND e.status=%s "
        + ("AND t.id IS NULL" if no_task else "")
    )
    cur.execute(cond, (preferred_id, status))
    row = cur.fetchone()
    if row is not None:
        return row
    cond = (
        "SELECT e.id, e.event_no, e.status, e.camera_id FROM event e "
        + ("LEFT JOIN disposal_task t ON t.event_id = e.id " if no_task else "")
        + "WHERE e.status=%s "
        + ("AND t.id IS NULL " if no_task else "")
        + "ORDER BY e.id LIMIT 1"
    )
    cur.execute(cond, (status,))
    return cur.fetchone()


def test_TC_06_03_assign_invalid_state():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-06-03.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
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
            "post-gate 登录 HTTP 200 / code == 0 / id=7 / accountType=post / areaId=6 / permissions 含 task:handle",
            resp_pg.status_code == 200
            and body_pg.get("code") == 0
            and user_pg.get("id") == 7
            and user_pg.get("accountType") == "post"
            and user_pg.get("areaId") == 6
            and "task:handle" in (user_pg.get("permissions") or []),
            f"status={resp_pg.status_code} user={user_pg}",
        )

        # ---- 动态选取 E1（无任务 pending）、E2（pending_accept）、E3（archived） ----
        with conn.cursor() as cur:
            e1 = _pick_event(cur, 170, "pending", no_task=True)
            e2 = _pick_event(cur, 177, "pending_accept")
            e3 = _pick_event(cur, 181, "archived")
            if e1 is None or e2 is None or e3 is None:
                rec.check("前置：存在 pending（无任务）/ pending_accept / archived 三种事件", False, f"e1={e1} e2={e2} e3={e3}")
                return
            ids = [int(e1["id"]), int(e2["id"]), int(e3["id"])]
            cur.execute("SELECT event_id, COUNT(*) AS c FROM disposal_task WHERE event_id IN (%s,%s,%s) GROUP BY event_id", ids)
            per_event_tasks_before = {int(r["event_id"]): int(r["c"]) for r in cur.fetchall()}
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
        events = [e1, e2, e3]
        event_task_counts_before = {int(e["id"]): per_event_tasks_before.get(int(e["id"]), 0) for e in events}
        rec.note(
            "前置：三事件与全局基准",
            f"- E1（pending，无任务）：`{json.dumps(e1, ensure_ascii=False, default=str)}`，任务行数 {event_task_counts_before[int(e1['id'])]}\n"
            f"- E2（pending_accept）：`{json.dumps(e2, ensure_ascii=False, default=str)}`，任务行数 {event_task_counts_before[int(e2['id'])]}\n"
            f"- E3（archived）：`{json.dumps(e3, ensure_ascii=False, default=str)}`，任务行数 {event_task_counts_before[int(e3['id'])]}\n"
            f"- 全局：disposal_task={task_count_before}/{task_max_before} task_progress={progress_count_before}/{progress_max_before} "
            f"system_log={log_count_before}/{log_max_before} event_review={review_count_before}/{review_max_before}",
        )
        rec.check(
            "前置：E1（170）status=pending 且无 disposal_task；E2（177）status=pending_accept；E3（181）status=archived",
            e1["status"] == "pending"
            and event_task_counts_before[int(e1["id"])] == 0
            and e2["status"] == "pending_accept"
            and e3["status"] == "archived",
            f"e1={e1} e2={e2} e3={e3} task_counts={event_task_counts_before}",
        )
        rec.note(
            "实际命中的事件",
            f"- E1={e1['id']}（{e1['event_no']}）；E2={e2['id']}（{e2['event_no']}）；E3={e3['id']}（{e3['event_no']}）",
        )

        # ---- 三次人工指派请求 ----
        attempts = [
            ("E1 pending", e1, "pending"),
            ("E2 pending_accept", e2, "pending_accept"),
            ("E3 archived", e3, "archived"),
        ]
        req_logs = []
        results = []
        for label, ev, expected_status in attempts:
            body_req = {"eventId": int(ev["id"]), "assigneeId": 7}
            resp = client.post("/tasks", json=body_req, headers=headers_ad)
            body = resp.json() if resp.content else {}
            results.append((label, expected_status, resp.status_code, body, resp.text[:400]))
            req_logs.append(
                f"- {label}：`POST {BASE}/tasks` body=`{json.dumps(body_req, ensure_ascii=False)}` "
                f"→ HTTP {resp.status_code} `{json.dumps(body, ensure_ascii=False)}`"
            )
        rec.note("三次人工指派请求与响应", "\n".join(req_logs))
        for label, expected_status, status_code, body, raw in results:
            rec.check(
                f"{label}：HTTP 409 / code == 40901 / message == 该事件不在待派发状态 / data.status == {expected_status}",
                status_code == 409
                and body.get("code") == 40901
                and body.get("message") == "该事件不在待派发状态"
                and isinstance(body.get("data"), dict)
                and body["data"].get("status") == expected_status,
                f"status={status_code} body={raw}",
            )

        # ---- 事件详情 ----
        detail_logs = []
        for label, ev, expected_status in attempts:
            eid = int(ev["id"])
            resp = client.get(f"/events/{eid}", headers=headers_ad)
            body = resp.json() if resp.content else {}
            data = body.get("data") or {}
            detail_logs.append(
                f"- GET /events/{eid}（{label}）：HTTP {resp.status_code} code={body.get('code')} status={data.get('status')}"
            )
            rec.check(
                f"GET /events/{eid}（{label}）：HTTP 200 / code == 0 / data.status == {expected_status}",
                resp.status_code == 200 and body.get("code") == 0 and data.get("status") == expected_status,
                f"status={resp.status_code} data_status={data.get('status')}",
            )
        rec.note("事件详情查询", "\n".join(detail_logs))

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            placeholders = ",".join(["%s"] * len(ids))
            cur.execute(f"SELECT id, event_no, status FROM event WHERE id IN ({placeholders}) ORDER BY id", ids)
            events_after = {int(r["id"]): r for r in cur.fetchall()}
            cur.execute(
                f"SELECT event_id, COUNT(*) AS c FROM disposal_task WHERE event_id IN ({placeholders}) GROUP BY event_id",
                ids,
            )
            per_event_tasks_after = {int(r["event_id"]): int(r["c"]) for r in cur.fetchall()}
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
            f"- 三事件：`{json.dumps(events_after, ensure_ascii=False, default=str)}`\n"
            f"- 各事件 disposal_task 行数：前 {event_task_counts_before} → 后 { {k: per_event_tasks_after.get(k, 0) for k in ids} }\n"
            f"- 全局：disposal_task {task_count_before}/{task_max_before} → {task_after}；"
            f"task_progress {progress_count_before}/{progress_max_before} → {progress_after}；"
            f"system_log {log_count_before}/{log_max_before} → {log_after}；"
            f"event_review {review_count_before}/{review_max_before} → {review_after}",
        )
        rec.check(
            "库：E1 保持 pending、E2 保持 pending_accept、E3 保持 archived",
            events_after.get(int(e1["id"]), {}).get("status") == "pending"
            and events_after.get(int(e2["id"]), {}).get("status") == "pending_accept"
            and events_after.get(int(e3["id"]), {}).get("status") == "archived",
            f"events_after={events_after}",
        )
        rec.check(
            "库：三事件各自 disposal_task 行数不变（未新增任务）",
            all(per_event_tasks_after.get(k, 0) == event_task_counts_before.get(k, 0) for k in ids),
            f"before={event_task_counts_before} after={per_event_tasks_after}",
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
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-06-03 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
