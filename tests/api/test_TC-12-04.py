r"""TC-12-04 非待复查状态（API）：admin 对 processing 任务与 done 任务提交 recheck。

校验 POST /api/v1/tasks/{T}/recheck 在非 pending_recheck 状态均 409 / 40901「该任务状态已变更」，
data.status 为当前状态（processing / done），任务与事件状态、finished_at、进度行数不变，
task_progress/event_review/system_log 总数与最大 id 不变。

断言来源：openspec/specs/task-dispatch/spec.md「复查 / 非待复查状态返回 40901」、
docs/04 §6、tests/CASES.md TC-12-04。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-12-04.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-12-04_{RUN_TS}.md"

NOTE_PASS = "复查通过测试"
NOTE_RETURN = "缺少现场照片，请补充"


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
            f"# TC-12-04 执行报告（API） {RUN_TS}",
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


def _pick_task(cur, preferred_id, status, event_status):
    cur.execute(
        "SELECT t.id AS task_id, t.task_no, t.status, t.finished_at, t.event_id, "
        "e.event_no, e.status AS event_status "
        "FROM disposal_task t JOIN event e ON e.id = t.event_id "
        "WHERE t.id=%s AND t.status=%s AND e.status=%s",
        (preferred_id, status, event_status),
    )
    row = cur.fetchone()
    if row is not None:
        return row
    cur.execute(
        "SELECT t.id AS task_id, t.task_no, t.status, t.finished_at, t.event_id, "
        "e.event_no, e.status AS event_status "
        "FROM disposal_task t JOIN event e ON e.id = t.event_id "
        "WHERE t.status=%s AND e.status=%s ORDER BY t.id LIMIT 1",
        (status, event_status),
    )
    return cur.fetchone()


def test_TC_12_04_recheck_invalid_state():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-12-04.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)

        # ---- 登录 admin ----
        resp_login = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        body_login = resp_login.json() if resp_login.content else {}
        token = _get(body_login, "data", "token")
        user_info = _get(body_login, "data", "user", default={}) or {}
        permissions = user_info.get("permissions") or []
        headers = {"Authorization": f"Bearer {token}"}
        rec.note(
            "登录 admin",
            f"- 响应：HTTP {resp_login.status_code} code={body_login.get('code')} "
            f"user=`{json.dumps(user_info, ensure_ascii=False)}`",
        )
        if not rec.check(
            "admin 登录 HTTP 200 / code == 0 / token 非空 / accountType=personal / staffId=null / permissions 含 task:recheck",
            resp_login.status_code == 200
            and body_login.get("code") == 0
            and isinstance(token, str)
            and bool(token)
            and user_info.get("accountType") == "personal"
            and user_info.get("staffId") is None
            and "task:recheck" in permissions,
            f"status={resp_login.status_code} body={resp_login.text[:500]}",
        ):
            return

        # ---- 动态选取 T1（processing）与 T2（done） ----
        with conn.cursor() as cur:
            t1 = _pick_task(cur, 68, "processing", "processing")
            t2 = _pick_task(cur, 70, "done", "archived")
            if t1 is None or t2 is None:
                rec.check("前置：存在 processing 任务 T1 与 done 任务 T2", False, f"t1={t1} t2={t2}")
                return
            t1_id, t2_id = int(t1["task_id"]), int(t2["task_id"])
            e1_id, e2_id = int(t1["event_id"]), int(t2["event_id"])
            cur.execute("SELECT COUNT(*) AS c FROM task_progress WHERE task_id=%s", (t1_id,))
            t1_progress_before = int(cur.fetchone()["c"])
            cur.execute("SELECT COUNT(*) AS c FROM task_progress WHERE task_id=%s", (t2_id,))
            t2_progress_before = int(cur.fetchone()["c"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM task_progress")
            tp_row = cur.fetchone()
            progress_count_before, progress_max_before = int(tp_row["c"]), int(tp_row["m"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM event_review")
            rv_row = cur.fetchone()
            review_count_before, review_max_before = int(rv_row["c"]), int(rv_row["m"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
            log_row = cur.fetchone()
            log_count_before, log_max_before = int(log_row["c"]), int(log_row["m"])
        rec.note(
            "前置：动态选取的 T1 / T2 与基准",
            f"- T1（processing）：`{json.dumps(t1, ensure_ascii=False, default=str)}`，progress={t1_progress_before}\n"
            f"- T2（done）：`{json.dumps(t2, ensure_ascii=False, default=str)}`，progress={t2_progress_before}\n"
            f"- 全局：task_progress={progress_count_before}/{progress_max_before} "
            f"event_review={review_count_before}/{review_max_before} "
            f"system_log={log_count_before}/{log_max_before}",
        )
        rec.check(
            f"前置：T1（任务 {t1_id} / 事件 {e1_id}）为 processing 且 finished_at IS NULL；"
            f"T2（任务 {t2_id} / 事件 {e2_id}）为 done 且 finished_at 非空、事件 archived",
            t1["status"] == "processing"
            and t1["event_status"] == "processing"
            and t1["finished_at"] is None
            and t2["status"] == "done"
            and t2["event_status"] == "archived"
            and t2["finished_at"] is not None,
            f"t1={t1} t2={t2}",
        )
        if t1_id == 68:
            rec.check("T1 命中任务 68（TK-20261216-9002 / 事件 178）", t1["task_no"] == "TK-20261216-9002" and e1_id == 178, f"t1={t1}")
        else:
            rec.note("T1 未命中基线任务 68", f"- 实际命中：`{json.dumps(t1, ensure_ascii=False, default=str)}`")
        if t2_id == 70:
            rec.check("T2 命中任务 70（TK-20261216-9004 / 事件 180）", t2["task_no"] == "TK-20261216-9004" and e2_id == 180, f"t2={t2}")
        else:
            rec.note("T2 未命中基线任务 70", f"- 实际命中：`{json.dumps(t2, ensure_ascii=False, default=str)}`")

        # ---- 三次 recheck 请求 ----
        reqs = [
            ("① T1 pass", t1_id, {"result": "pass", "note": NOTE_PASS}, "processing"),
            ("② T1 return", t1_id, {"result": "return", "note": NOTE_RETURN}, "processing"),
            ("③ T2 pass", t2_id, {"result": "pass", "note": NOTE_PASS}, "done"),
        ]
        resp_log = []
        results = []
        for label, tid, body_req, expected_status in reqs:
            resp = client.post(f"/tasks/{tid}/recheck", json=body_req, headers=headers)
            body = resp.json() if resp.content else {}
            results.append((label, expected_status, resp.status_code, body, resp.text[:400]))
            resp_log.append(
                f"- {label}：`POST {BASE}/tasks/{tid}/recheck` body=`{json.dumps(body_req, ensure_ascii=False)}` "
                f"→ HTTP {resp.status_code} `{json.dumps(body, ensure_ascii=False)}`"
            )
        rec.note("三次 recheck 请求与响应", "\n".join(resp_log))
        for label, expected_status, status_code, body, raw in results:
            rec.check(
                f"{label}：HTTP 409 / code == 40901 / message == 该任务状态已变更 / data.status == {expected_status}",
                status_code == 409
                and body.get("code") == 40901
                and body.get("message") == "该任务状态已变更"
                and isinstance(body.get("data"), dict)
                and body["data"].get("status") == expected_status,
                f"status={status_code} body={raw}",
            )

        # ---- 详情查询 ----
        detail_log = []
        for label, tid, expected_status in (("T1", t1_id, "processing"), ("T2", t2_id, "done")):
            resp = client.get(f"/tasks/{tid}", headers=headers)
            body = resp.json() if resp.content else {}
            data = body.get("data") or {}
            detail_log.append(
                f"- GET /tasks/{tid}（{label}）→ HTTP {resp.status_code} status={data.get('status')} "
                f"statusLabel={data.get('statusLabel')} finishedAt={data.get('finishedAt')}"
            )
            rec.check(
                f"详情 {label}：GET /tasks/{tid} HTTP 200 / code == 0 / data.status == {expected_status}",
                resp.status_code == 200 and body.get("code") == 0 and data.get("status") == expected_status,
                f"status={resp.status_code} data={ {k: data.get(k) for k in ('status', 'statusLabel', 'finishedAt')} }",
            )
        rec.note("详情查询", "\n".join(detail_log))

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute("SELECT id, status, finished_at FROM disposal_task WHERE id=%s", (t1_id,))
            t1_after = cur.fetchone()
            cur.execute("SELECT id, status, finished_at FROM disposal_task WHERE id=%s", (t2_id,))
            t2_after = cur.fetchone()
            cur.execute("SELECT id, status FROM event WHERE id=%s", (e1_id,))
            e1_after = cur.fetchone()
            cur.execute("SELECT id, status FROM event WHERE id=%s", (e2_id,))
            e2_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM task_progress WHERE task_id=%s", (t1_id,))
            t1_progress_after = int(cur.fetchone()["c"])
            cur.execute("SELECT COUNT(*) AS c FROM task_progress WHERE task_id=%s", (t2_id,))
            t2_progress_after = int(cur.fetchone()["c"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM task_progress")
            tp_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM event_review")
            rv_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
            log_after = cur.fetchone()
        rec.note(
            "数据库结果",
            f"- T1 任务：`{json.dumps(t1_after, ensure_ascii=False, default=str)}`（前：{t1}）\n"
            f"- T2 任务：`{json.dumps(t2_after, ensure_ascii=False, default=str)}`（前：{t2}）\n"
            f"- 事件 {e1_id}：`{json.dumps(e1_after, ensure_ascii=False, default=str)}`；"
            f"事件 {e2_id}：`{json.dumps(e2_after, ensure_ascii=False, default=str)}`\n"
            f"- 进度：T1 {t1_progress_before} → {t1_progress_after}；T2 {t2_progress_before} → {t2_progress_after}\n"
            f"- 全局：task_progress {progress_count_before}/{progress_max_before} → {tp_after}；"
            f"event_review {review_count_before}/{review_max_before} → {rv_after}；"
            f"system_log {log_count_before}/{log_max_before} → {log_after}",
        )
        rec.check(
            "库：T1 status 保持 processing、finished_at 仍为 NULL；T2 status 保持 done、finished_at 与执行前一致",
            t1_after is not None
            and t1_after["status"] == "processing"
            and t1_after["finished_at"] is None
            and t2_after is not None
            and t2_after["status"] == "done"
            and t2_after["finished_at"] == t2["finished_at"],
            f"t1_after={t1_after} t2_after={t2_after} t2_before={t2}",
        )
        rec.check(
            f"库：事件 {e1_id} 保持 processing、事件 {e2_id} 保持 archived",
            e1_after is not None
            and e1_after["status"] == "processing"
            and e2_after is not None
            and e2_after["status"] == "archived",
            f"e1_after={e1_after} e2_after={e2_after}",
        )
        rec.check(
            f"库：T1 progress 行数仍为 {t1_progress_before}、T2 progress 行数仍为 {t2_progress_before}",
            t1_progress_after == t1_progress_before and t2_progress_after == t2_progress_before,
            f"T1 {t1_progress_before}->{t1_progress_after} T2 {t2_progress_before}->{t2_progress_after}",
        )
        rec.check(
            "库：全局 task_progress 总数与最大 id 不变（无新增 complete/return 行）",
            int(tp_after["c"]) == progress_count_before and int(tp_after["m"]) == progress_max_before,
            f"before={progress_count_before}/{progress_max_before} after={tp_after}",
        )
        rec.check(
            "库：event_review 总数与最大 id 不变",
            int(rv_after["c"]) == review_count_before and int(rv_after["m"]) == review_max_before,
            f"before={review_count_before}/{review_max_before} after={rv_after}",
        )
        rec.check(
            "库：system_log 总数与最大 id 不变",
            int(log_after["c"]) == log_count_before and int(log_after["m"]) == log_max_before,
            f"before={log_count_before}/{log_max_before} after={log_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-12-04 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
