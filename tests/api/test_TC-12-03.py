r"""TC-12-03 退回原因为空（API）：admin 对 pending_recheck 任务 69 提交 return 但缺 note / 空串 / 纯空白，
均 HTTP 400 / code=40001「参数校验失败：退回时必须填写复查意见」/ data=null；
任务 69 与事件 179 保持 pending_recheck，不新增复核、进度或日志。

断言来源：openspec/specs/task-dispatch/spec.md「复查 / 退回缺少意见返回 40001」、
docs/course/测试用例表.md TC-12-03、tests/CASES.md TC-12-03。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-12-03.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-12-03_{RUN_TS}.md"
TASK_ID = 69
EVENT_ID = 179
EXPECTED_MSG = "参数校验失败：退回时必须填写复查意见"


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
            f"# TC-12-03 执行报告（API） {RUN_TS}",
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


def _stats(cur):
    out = {}
    for t in ("event_review", "task_progress", "system_log"):
        cur.execute(f"SELECT COUNT(*) AS c FROM {t}")
        c = cur.fetchone()["c"]
        cur.execute(f"SELECT COALESCE(MAX(id),0) AS m FROM {t}")
        m = cur.fetchone()["m"]
        out[t] = (c, m)
    return out


def test_TC_12_03_return_without_note():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D://software//Anaconda3//envs//cg-api//python.exe -m pytest tests//api//test_TC-12-03.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    temp_restore = None
    task_id = TASK_ID
    event_id = EVENT_ID
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        # 动态选取 pending_recheck 任务与事件（单独运行命中任务 69/事件 179）；
        # run_all 顺序中 TC-12-01/TC-12-02 已使 69 结束、且无 pending_recheck 遗留时，
        # 参考 TC-12-05 的 temporary_sql 方式：临时把一件 processing 任务/事件置为 pending_recheck，收尾恢复。
        with conn.cursor() as cur:
            cur.execute(
                "SELECT t.id AS task_id, t.task_no, t.status, t.handler_staff_id, t.finished_at, "
                "t.submitted_at, t.event_id, e.event_no, e.status AS event_status, u.username "
                "FROM disposal_task t JOIN event e ON e.id=t.event_id JOIN user u ON u.id=t.assignee_id "
                "WHERE t.status='pending_recheck' AND e.status='pending_recheck' "
                "AND u.account_type='post' AND u.status=1 AND u.deleted_at IS NULL "
                "ORDER BY t.id LIMIT 1"
            )
            target = cur.fetchone()
            picked_mode = "existing"
            if target is None:
                cur.execute(
                    "SELECT t.id AS task_id, t.task_no, t.status, t.handler_staff_id, t.finished_at, "
                    "t.submitted_at, t.event_id, e.event_no, e.status AS event_status, u.username "
                    "FROM disposal_task t JOIN event e ON e.id=t.event_id JOIN user u ON u.id=t.assignee_id "
                    "WHERE t.status='processing' AND e.status='processing' "
                    "AND u.account_type='post' AND u.status=1 AND u.deleted_at IS NULL "
                    "ORDER BY t.id LIMIT 1"
                )
                base = cur.fetchone()
                if base is None:
                    rec.check("前置：存在 pending_recheck 任务，或可临时置为 pending_recheck 的 processing 任务", False, "无候选任务")
                    return
                picked_mode = "temporary_sql"
                task_id = int(base["task_id"])
                event_id = int(base["event_id"])
                temp_restore = {
                    "task_status": base["status"],
                    "task_submitted_at": base["submitted_at"],
                    "task_finished_at": base["finished_at"],
                    "event_status": base["event_status"],
                }
                cur.execute(
                    "UPDATE disposal_task SET status='pending_recheck' WHERE id=%s", (task_id,)
                )
                cur.execute(
                    "UPDATE event SET status='pending_recheck' WHERE id=%s", (event_id,)
                )
                cur.execute(
                    "SELECT t.id AS task_id, t.task_no, t.status, t.handler_staff_id, t.finished_at, "
                    "t.submitted_at, t.event_id, e.event_no, e.status AS event_status, u.username "
                    "FROM disposal_task t JOIN event e ON e.id=t.event_id JOIN user u ON u.id=t.assignee_id "
                    "WHERE t.id=%s",
                    (task_id,),
                )
                target = cur.fetchone()
            else:
                task_id = int(target["task_id"])
                event_id = int(target["event_id"])
            if target is None:
                cur.execute("SELECT id, task_no, status, handler_staff_id, finished_at, submitted_at FROM disposal_task WHERE id=%s", (task_id,))
                task_before = cur.fetchone()
                cur.execute("SELECT id, status FROM event WHERE id=%s", (event_id,))
                event_before = cur.fetchone()
            else:
                cur.execute("SELECT id, task_no, status, handler_staff_id, finished_at, submitted_at FROM disposal_task WHERE id=%s", (task_id,))
                task_before = cur.fetchone()
                cur.execute("SELECT id, status FROM event WHERE id=%s", (event_id,))
                event_before = cur.fetchone()
            stats_before = _stats(cur)

        rec.note(
            "前置：选取待复查任务与基线",
            f"- 选取方式：{picked_mode}\n"
            f"- 任务：`{json.dumps(task_before, ensure_ascii=False, default=str)}`；事件：`{json.dumps(event_before, ensure_ascii=False, default=str)}`\n"
            f"- 表计数/最大 id：{stats_before}",
        )
        login = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        login_json = login.json() if login.content else {}
        token = (login_json.get("data") or {}).get("token") or ""
        headers = {"Authorization": f"Bearer {token}"}
        rec.note(
            "前置：admin 登录与基线",
            f"- 登录 HTTP {login.status_code} / code={login_json.get('code')} / token 非空={bool(token)}",
        )
        ok_pre = rec.check(
            f"前置：admin 登录成功；任务 {task_id} pending_recheck（finished_at NULL）；事件 {event_id} pending_recheck",
            login.status_code == 200 and login_json.get("code") == 0 and bool(token)
            and task_before is not None and task_before["status"] == "pending_recheck"
            and task_before["finished_at"] is None
            and event_before is not None and event_before["status"] == "pending_recheck",
            f"login={login.status_code} task={task_before} event={event_before}",
        )
        if not ok_pre:
            return

        rd0 = client.get(f"/tasks/{task_id}", headers=headers)
        jd0 = rd0.json() if rd0.content else {}
        d0 = jd0.get("data") or {}
        progress0 = d0.get("progress") or []
        feedbacks0 = d0.get("feedbacks") or []

        cases = [
            ("①", {"result": "return"}),
            ("②", {"result": "return", "note": ""}),
            ("②", {"result": "return", "note": "   "}),
        ]
        results = []
        for tag, body in cases:
            r = client.post(f"/tasks/{task_id}/recheck", json=body, headers=headers)
            j = r.json() if r.content else {}
            results.append((tag, body, r.status_code, j))
        rec.note(
            "退回未填原因",
            "\n".join(
                f"- {tag} body={body}：HTTP {code} / code={j.get('code')} / message={j.get('message')} / data={j.get('data')}"
                for tag, body, code, j in results
            ),
        )
        for tag, body, code, j in results:
            rec.check(
                f"{tag} body={body}：HTTP 400 / code=40001 / message「{EXPECTED_MSG}」/ data=null",
                code == 400 and j.get("code") == 40001 and j.get("message") == EXPECTED_MSG and j.get("data") is None,
                f"status={code} body={str(j)[:300]}",
            )

        rd = client.get(f"/tasks/{task_id}", headers=headers)
        jd = rd.json() if rd.content else {}
        d = jd.get("data") or {}
        progress = d.get("progress") or []
        feedbacks = d.get("feedbacks") or []
        rec.note(
            f"③ GET /tasks/{task_id}",
            f"- HTTP {rd.status_code} / code={jd.get('code')} / status={d.get('status')} / finishedAt={d.get('finishedAt')} / "
            f"eventStatus={(d.get('event') or {}).get('eventStatus')} / progress={len(progress)}（基线 {len(progress0)}） / feedbacks={len(feedbacks)}（基线 {len(feedbacks0)}）",
        )
        rec.check(
            "③ 详情：status=pending_recheck / finishedAt=null / 事件 pending_recheck / progress 与 feedbacks 条数不变",
            rd.status_code == 200
            and jd.get("code") == 0
            and d.get("status") == "pending_recheck"
            and d.get("finishedAt") is None
            and (d.get("event") or {}).get("eventStatus") == "pending_recheck"
            and len(progress) == len(progress0)
            and len(feedbacks) == len(feedbacks0),
            f"status={rd.status_code} body={rd.text[:400]}",
        )

        with conn.cursor() as cur:
            cur.execute("SELECT id, status, finished_at FROM disposal_task WHERE id=%s", (task_id,))
            task_after = cur.fetchone()
            cur.execute("SELECT id, status FROM event WHERE id=%s", (event_id,))
            event_after = cur.fetchone()
            stats_after = _stats(cur)
        rec.note(
            "数据库：失败请求前后",
            f"- 任务 {task_id}：{task_after}；事件 {event_id}：{event_after}\n- 表计数/最大 id：{stats_before} -> {stats_after}",
        )
        rec.check(
            f"DB：任务 {task_id} 仍 pending_recheck、finished_at NULL；事件 {event_id} 仍 pending_recheck",
            task_after["status"] == "pending_recheck" and task_after["finished_at"] is None and event_after["status"] == "pending_recheck",
            f"task={task_after} event={event_after}",
        )
        rec.check(
            "DB：event_review/task_progress/system_log 计数与最大 id 不变",
            stats_after == stats_before,
            f"before={stats_before} after={stats_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            try:
                if temp_restore is not None and task_id:
                    with conn.cursor() as cur:
                        cur.execute(
                            "UPDATE disposal_task SET status=%s, submitted_at=%s, finished_at=%s WHERE id=%s",
                            (
                                temp_restore["task_status"],
                                temp_restore["task_submitted_at"],
                                temp_restore["task_finished_at"],
                                task_id,
                            ),
                        )
                        cur.execute(
                            "UPDATE event SET status=%s WHERE id=%s",
                            (temp_restore["event_status"], event_id),
                        )
                        cur.execute("SELECT status FROM disposal_task WHERE id=%s", (task_id,))
                        restored_task = cur.fetchone()
                        cur.execute("SELECT status FROM event WHERE id=%s", (event_id,))
                        restored_event = cur.fetchone()
                    rec.check(
                        f"收尾：临时置为 pending_recheck 的任务 {task_id} 与事件 {event_id} 已恢复原状态",
                        restored_task["status"] == temp_restore["task_status"]
                        and restored_event["status"] == temp_restore["event_status"],
                        f"task={restored_task} event={restored_event} restore={temp_restore}",
                    )
            except Exception:
                pass
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-12-03(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
