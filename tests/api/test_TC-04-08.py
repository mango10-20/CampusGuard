r"""TC-04-08 并发复核（API）：admin 与 admin01 同时复核同一 pending 事件（valid / invalid）。

动态选取一条 pending、无任务、摄像头归属启用区域且该区域有启用岗位账号的事件 E
（单独运行基线命中事件 170，CAM-01 教学楼 → post-teach id=2；run_all 命中剩余 pending 事件）。
两线程 + 同步栅栏同时发起：admin 提交 {"result":"valid"}，admin01 提交 {"result":"invalid"}。
断言恰有一个 HTTP 200、另一个 409/40901「该事件已被他人复核」；该事件 event_review 仅新增 1 行、
事件最终状态与获胜方一致；valid 获胜时才新增 disposal_task / task_progress。断言完成后清理本用例
新增行并把事件恢复为 pending，避免消耗下游 TC-IT-03 所需 pending 事件。

断言来源：openspec/specs/event-review/spec.md「并发复核只有一个成功」、
docs/05 §1.4、docs/course/测试用例表.md TC-04-08、tests/CASES.md TC-04-08。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-04-08.py -q
"""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx
import pymysql

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://127.0.0.1:8000/api/v1"
REPORT_DIR = ROOT / "tests" / "reports"
RUN_TS = datetime.now().strftime("%Y%m%d_%H%M%S")
REPORT_PATH = REPORT_DIR / f"run_TC-04-08_{RUN_TS}.md"

ADMIN_ID = 1
ADMIN01_ID = 16
STAFF_ID = None  # admin/admin01 不绑定自然人（allow-personal-account-without-staff）
EXPECTED_ASSIGNEE_ID = 2
EXPECTED_ASSIGNEE_NAME = "教学楼保安亭"
EXPECTED_AREA_NAME = "教学楼"
TASK_NO_PATTERN = re.compile(r"^TK-\d{8}-\d{4}$")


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
            f"# TC-04-08 执行报告（API） {RUN_TS}",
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


def _log_detail(raw):
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8", errors="replace")
    if isinstance(raw, str):
        try:
            return json.loads(raw) or {}
        except Exception:
            return {}
    return raw or {}


def _login(rec, label, username, password="Admin@123"):
    with httpx.Client(base_url=BASE, timeout=15.0) as client:
        resp = client.post("/auth/login", json={"username": username, "password": password})
        body = resp.json() if resp.content else {}
    token = _get(body, "data", "token")
    user = _get(body, "data", "user", default={}) or {}
    rec.note(
        f"登录 {label}",
        f"- 响应：HTTP {resp.status_code} code={body.get('code')} token={'有' if token else '无'} "
        f"user=`{json.dumps(user, ensure_ascii=False)}`",
    )
    ok = (
        resp.status_code == 200
        and body.get("code") == 0
        and isinstance(token, str)
        and bool(token)
        and user.get("id") == (ADMIN_ID if username == "admin" else ADMIN01_ID)
        and user.get("accountType") == "personal"
        and user.get("staffId") == STAFF_ID
        and "event:review" in (user.get("permissions") or [])
    )
    rec.check(
        f"{label} 登录 HTTP 200 / code == 0 / token 非空 / personal / staffId == null / 具备 event:review",
        ok,
        f"status={resp.status_code} body={resp.text[:500]}",
    )
    return token, user


def _post_review(base_url, token, event_id, payload, barrier, holder, key):
    try:
        with httpx.Client(base_url=base_url, timeout=20.0) as client:
            barrier.wait(timeout=10)
            resp = client.post(
                f"/events/{event_id}/review",
                json=payload,
                headers={"Authorization": f"Bearer {token}"},
            )
            body = resp.json() if resp.content else {}
            holder[key] = {"status": resp.status_code, "body": body, "text": resp.text[:800]}
    except Exception as exc:  # noqa: BLE001
        holder[key] = {"error": f"{type(exc).__name__}: {exc}"}


def test_TC_04_08_concurrent_review():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-04-08.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    selected_event_id = None
    before_ids = {"review": 0, "task": 0, "progress": 0, "log": 0}
    baseline_captured = False
    cleanup_done = False
    try:
        token_admin, user_admin = _login(rec, "admin", "admin")
        token_admin01, user_admin01 = _login(rec, "admin01", "admin01")
        if not token_admin or not token_admin01:
            return
        headers_admin = {"Authorization": f"Bearer {token_admin}"}

        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)

        # ---- 前置：动态选取 pending 事件（无任务、区域启用、岗位账号启用）----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT e.id, e.event_no, e.event_type, e.event_level, e.status, e.camera_id, "
                "e.snapshot_path, c.name AS camera_name, c.area_id, a.name AS area_name, "
                "u.id AS post_id, u.real_name AS post_name, u.username AS post_username "
                "FROM event e JOIN camera c ON c.id = e.camera_id "
                "JOIN area a ON a.id = c.area_id LEFT JOIN user u ON u.area_id = a.id "
                "AND u.account_type='post' AND u.status=1 AND u.deleted_at IS NULL "
                "WHERE e.status='pending' AND a.enabled=1 AND u.id IS NOT NULL "
                "AND NOT EXISTS (SELECT 1 FROM disposal_task t WHERE t.event_id=e.id) "
                "ORDER BY e.id LIMIT 1"
            )
            target = cur.fetchone()
        rec.note(
            "前置：动态选取 pending 事件 E",
            f"- 选取结果：`{json.dumps(target, ensure_ascii=False, default=str)}`",
        )
        if not rec.check(
            "前置：存在 pending、无任务、区域启用且有启用岗位账号的事件 E",
            target is not None
            and target["status"] == "pending"
            and target["post_username"] == "post-teach"
            and target["post_id"] == EXPECTED_ASSIGNEE_ID
            and target["post_name"] == EXPECTED_ASSIGNEE_NAME
            and target["area_name"] == EXPECTED_AREA_NAME,
            f"target={target}",
        ):
            return
        selected_event_id = int(target["id"])

        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM event_review WHERE event_id=%s", (selected_event_id,))
            review_event_before = int(cur.fetchone()["c"])
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task WHERE event_id=%s", (selected_event_id,))
            task_event_before = int(cur.fetchone()["c"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM event_review")
            r = cur.fetchone()
            before_ids["review"] = int(r["m"])
            review_count_before, review_max_before = int(r["c"]), int(r["m"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM disposal_task")
            r = cur.fetchone()
            before_ids["task"] = int(r["m"])
            task_count_before, task_max_before = int(r["c"]), int(r["m"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM task_progress")
            r = cur.fetchone()
            before_ids["progress"] = int(r["m"])
            progress_count_before, progress_max_before = int(r["c"]), int(r["m"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
            r = cur.fetchone()
            before_ids["log"] = int(r["m"])
            log_count_before, log_max_before = int(r["c"]), int(r["m"])
            baseline_captured = True
        rec.note(
            "执行前基线",
            f"- 事件 E={selected_event_id}：event_review={review_event_before} disposal_task={task_event_before}\n"
            f"- 全局计数：review={review_count_before}/{review_max_before} task={task_count_before}/{task_max_before} "
            f"progress={progress_count_before}/{progress_max_before} log={log_count_before}/{log_max_before}",
        )

        # ---- 并发发起：admin valid、admin01 invalid ----
        barrier = threading.Barrier(2)
        holder = {}
        t1 = threading.Thread(
            target=_post_review,
            args=(BASE, token_admin, selected_event_id, {"result": "valid"}, barrier, holder, "admin"),
        )
        t2 = threading.Thread(
            target=_post_review,
            args=(BASE, token_admin01, selected_event_id, {"result": "invalid"}, barrier, holder, "admin01"),
        )
        t1.start()
        t2.start()
        t1.join(timeout=25)
        t2.join(timeout=25)
        res_admin = holder.get("admin", {})
        res_admin01 = holder.get("admin01", {})
        rec.note(
            "并发复核响应",
            f"- admin（valid）：`{json.dumps(res_admin, ensure_ascii=False)}`\n"
            f"- admin01（invalid）：`{json.dumps(res_admin01, ensure_ascii=False)}`",
        )
        rec.check(
            "并发请求均正常返回（无异常）",
            "error" not in res_admin and "error" not in res_admin01 and bool(res_admin) and bool(res_admin01),
            f"admin={res_admin} admin01={res_admin01}",
        )
        statuses = [res_admin.get("status"), res_admin01.get("status")]
        rec.check(
            "两个响应恰有一个 HTTP 200、另一个 HTTP 409（实际状态码 200/409）",
            sorted(statuses) == [200, 409],
            f"statuses={statuses}",
        )
        if sorted(statuses) != [200, 409]:
            return

        win_key = "admin" if res_admin.get("status") == 200 else "admin01"
        lose_key = "admin01" if win_key == "admin" else "admin"
        win_res, lose_res = holder[win_key], holder[lose_key]
        win_body = win_res["body"] or {}
        lose_body = lose_res["body"] or {}
        win_data = win_body.get("data") if isinstance(win_body.get("data"), dict) else {}
        lose_data = lose_body.get("data") if isinstance(lose_body.get("data"), dict) else {}
        win_is_admin = win_key == "admin"
        win_user_id = ADMIN_ID if win_is_admin else ADMIN01_ID
        win_result = "valid" if win_is_admin else "invalid"
        expected_status = "pending_accept" if win_is_admin else "false_alarm"
        rec.note(
            "获胜方与预期",
            f"- 获胜方：{win_key}（user id={win_user_id}，请求 result={win_result}）\n"
            f"- 失败方：{lose_key}",
        )

        rec.check(
            "HTTP 200 响应：code == 0、data.eventId == E、data.status 与获胜请求一致、data.dispatch 正确",
            win_body.get("code") == 0
            and win_data.get("eventId") == selected_event_id
            and win_data.get("status") == expected_status
            and (
                (
                    win_data.get("dispatch", {}).get("dispatched") is True
                    and win_data.get("dispatch", {}).get("assigneeId") == EXPECTED_ASSIGNEE_ID
                    and win_data.get("dispatch", {}).get("assigneeName") == EXPECTED_ASSIGNEE_NAME
                    and win_data.get("dispatch", {}).get("areaName") == EXPECTED_AREA_NAME
                    and TASK_NO_PATTERN.match(str(win_data.get("dispatch", {}).get("taskNo") or ""))
                )
                if win_is_admin
                else win_data.get("dispatch") is None
            ),
            f"win_body={win_body}",
        )
        rec.check(
            "HTTP 409 响应：code == 40901、message == 该事件已被他人复核、data.status 等于 200 方状态",
            lose_body.get("code") == 40901
            and lose_body.get("message") == "该事件已被他人复核"
            and lose_data.get("status") == expected_status,
            f"lose_body={lose_body}",
        )

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute("SELECT id, status FROM event WHERE id=%s", (selected_event_id,))
            event_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM event_review WHERE event_id=%s", (selected_event_id,))
            review_event_after = int(cur.fetchone()["c"])
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task WHERE event_id=%s", (selected_event_id,))
            task_event_after = int(cur.fetchone()["c"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM event_review")
            r = cur.fetchone()
            review_count_after, review_max_after = int(r["c"]), int(r["m"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM disposal_task")
            r = cur.fetchone()
            task_count_after, task_max_after = int(r["c"]), int(r["m"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM task_progress")
            r = cur.fetchone()
            progress_count_after, progress_max_after = int(r["c"]), int(r["m"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
            r = cur.fetchone()
            log_count_after, log_max_after = int(r["c"]), int(r["m"])
            cur.execute(
                "SELECT id, event_id, review_type, result, reviewer_id, staff_id, note "
                "FROM event_review WHERE id > %s ORDER BY id",
                (review_max_before,),
            )
            new_reviews = cur.fetchall()
            cur.execute(
                "SELECT id, event_id, assignee_id, assigner_id, status, task_no "
                "FROM disposal_task WHERE id > %s ORDER BY id",
                (task_max_before,),
            )
            new_tasks = cur.fetchall()
            cur.execute(
                "SELECT id, task_id, action, staff_id FROM task_progress WHERE id > %s ORDER BY id",
                (progress_max_before,),
            )
            new_progress = cur.fetchall()
            cur.execute(
                "SELECT id, module, action, target_type, target_id, detail FROM system_log "
                "WHERE id > %s ORDER BY id",
                (log_max_before,),
            )
            new_logs = cur.fetchall()

        rec.note(
            "数据库落库结果",
            f"- 事件 E 最终：`{json.dumps(event_after, ensure_ascii=False, default=str)}`\n"
            f"- 该事件 event_review 行数：{review_event_before}->{review_event_after}，"
            f"新增行：`{json.dumps(new_reviews, ensure_ascii=False, default=str)}`\n"
            f"- 该事件 disposal_task 行数：{task_event_before}->{task_event_after}，"
            f"全局 task 最大 id：{task_max_before}->{task_max_after}，"
            f"新增任务：`{json.dumps(new_tasks, ensure_ascii=False, default=str)}`\n"
            f"- 新增 task_progress：`{json.dumps(new_progress, ensure_ascii=False, default=str)}`\n"
            f"- 新增 system_log：`{json.dumps(new_logs, ensure_ascii=False, default=str)}`",
        )
        rec.check(
            "事件 E 最终 status == 200 方状态",
            event_after is not None and event_after["status"] == expected_status,
            f"event_after={event_after} expected={expected_status}",
        )
        new_review = new_reviews[0] if len(new_reviews) == 1 else None
        rec.check(
            "该事件 event_review 仅新增 1 行（review_type=initial、result=获胜请求值、reviewer_id=获胜方、staff_id=null）",
            review_event_after == review_event_before + 1
            and review_count_after == review_count_before + 1
            and review_max_after > review_max_before
            and len(new_reviews) == 1
            and new_review is not None
            and new_review["event_id"] == selected_event_id
            and new_review["review_type"] == "initial"
            and new_review["result"] == win_result
            and new_review["reviewer_id"] == win_user_id
            and new_review["staff_id"] == STAFF_ID,
            f"new_reviews={new_reviews}",
        )
        review_log = next(
            (row for row in new_logs if row["module"] == "event" and row["action"] == "event.review"),
            None,
        )
        log_detail = _log_detail(review_log["detail"]) if review_log else {}
        rec.check(
            "system_log 新增恰 1 行 module=event、action=event.review，detail 含 fromStatus=pending、toStatus=获胜状态",
            len(new_logs) == 1
            and review_log is not None
            and review_log["target_type"] == "event"
            and review_log["target_id"] == str(selected_event_id)
            and log_detail.get("fromStatus") == "pending"
            and log_detail.get("toStatus") == expected_status,
            f"new_logs={new_logs}",
        )
        if win_is_admin:
            new_task = new_tasks[0] if len(new_tasks) == 1 else None
            rec.check(
                "valid 获胜：该事件新增 1 行 disposal_task（status=pending_accept、assignee_id=2、assigner_id=1）",
                task_event_after == task_event_before + 1
                and task_count_after == task_count_before + 1
                and len(new_tasks) == 1
                and new_task is not None
                and new_task["event_id"] == selected_event_id
                and new_task["status"] == "pending_accept"
                and new_task["assignee_id"] == EXPECTED_ASSIGNEE_ID
                and new_task["assigner_id"] == win_user_id
                and TASK_NO_PATTERN.match(str(new_task["task_no"] or "")),
                f"new_tasks={new_tasks}",
            )
            rec.check(
                "valid 获胜：新增 1 行 task_progress（action=create、staff_id=null）且对应新任务",
                progress_count_after == progress_count_before + 1
                and len(new_progress) == 1
                and new_task is not None
                and new_progress[0]["task_id"] == new_task["id"]
                and new_progress[0]["action"] == "create"
                and new_progress[0]["staff_id"] == STAFF_ID,
                f"new_progress={new_progress}",
            )
        else:
            rec.check(
                "invalid 获胜：该事件 disposal_task 行数不变、全局 task 与 progress 最大 id 不变",
                task_event_after == task_event_before
                and task_count_after == task_count_before
                and task_max_after == task_max_before
                and progress_count_after == progress_count_before
                and progress_max_after == progress_max_before
                and len(new_tasks) == 0
                and len(new_progress) == 0,
                f"task_event={task_event_before}->{task_event_after} "
                f"task_max={task_max_before}->{task_max_after} "
                f"progress_max={progress_max_before}->{progress_max_after}",
            )

        det = client.get(f"/events/{selected_event_id}", headers=headers_admin)
        det_body = det.json() if det.content else {}
        rec.check(
            "GET /events/{E}（admin token）HTTP 200、data.status 与库一致",
            det.status_code == 200
            and det_body.get("code") == 0
            and _get(det_body, "data", "status") == expected_status,
            f"HTTP {det.status_code} status={_get(det_body, 'data', 'status')}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        # 清理本用例新增行并恢复事件为 pending（避免影响下游用例）
        if conn is not None and selected_event_id is not None and baseline_captured:
            try:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM task_progress WHERE id > %s", (before_ids["progress"],))
                    cur.execute("DELETE FROM disposal_task WHERE id > %s", (before_ids["task"],))
                    cur.execute("DELETE FROM event_review WHERE id > %s", (before_ids["review"],))
                    cur.execute("DELETE FROM system_log WHERE id > %s", (before_ids["log"],))
                    cur.execute("UPDATE event SET status='pending' WHERE id=%s", (selected_event_id,))
                cleanup_done = True
            except Exception as exc:  # noqa: BLE001
                rec.note("清理异常", f"- {type(exc).__name__}: {exc}")
        if conn is not None:
            conn.close()
        client.close()
        rec.note(
            "收尾清理",
            f"- 清理新增行并恢复事件 {selected_event_id} 为 pending：{'成功' if cleanup_done else '未执行/失败'}",
        )
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-04-08 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
