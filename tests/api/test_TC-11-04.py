r"""TC-11-04 重复接单（API）：对 processing 任务重复提交合法 accept 请求。

校验 POST /api/v1/tasks/{T}/accept 两次均 409 / 40901「该任务状态已变更」/ data.status=processing，
任务与事件状态、handler_staff_id、accepted_at/started_at 不变，详情 progress/feedbacks 不变，
task_progress/system_log/disposal_task/event_review 总数与最大 id 不变。

断言来源：openspec/specs/task-dispatch/spec.md「接单 / 重复接单或状态不符返回 40901」、
docs/04 §6、tests/CASES.md TC-11-04。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-11-04.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-11-04_{RUN_TS}.md"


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
            f"# TC-11-04 执行报告（API） {RUN_TS}",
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


def _parse_iso(value):
    return datetime.fromisoformat(value) if isinstance(value, str) else None


def test_TC_11_04_duplicate_accept():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-11-04.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)

        # ---- 动态选取 processing 任务、承接岗位账号 P 与值守人 S ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT t.id AS task_id, t.task_no, t.status, t.assignee_id, t.handler_staff_id, "
                "t.accepted_at, t.started_at, e.id AS event_id, e.event_no, e.status AS event_status, "
                "cam.area_id, u.username, u.real_name, u.area_id AS user_area_id, "
                "st.name AS staff_name, st.area_id AS staff_area_id, st.enabled AS staff_enabled "
                "FROM disposal_task t "
                "JOIN event e ON e.id = t.event_id "
                "JOIN camera cam ON cam.id = e.camera_id "
                "JOIN user u ON u.id = t.assignee_id "
                "JOIN staff st ON st.id = t.handler_staff_id "
                "WHERE t.status='processing' AND e.status='processing' "
                "AND u.account_type='post' AND u.status=1 AND u.deleted_at IS NULL "
                "AND u.area_id=cam.area_id AND st.enabled=1 AND st.area_id=u.area_id "
                "ORDER BY t.id LIMIT 1"
            )
            picked = cur.fetchone()
        if picked is None:
            rec.check("前置：存在 processing 任务且承接岗位账号/值守人合法", False, "未找到符合条件的任务")
            return
        task_id = int(picked["task_id"])
        event_id = int(picked["event_id"])
        staff_id = int(picked["handler_staff_id"])
        staff_name = picked["staff_name"]
        username = picked["username"]
        expected_area = int(picked["area_id"])

        rec.note(
            "动态选取的任务与账号",
            f"- 任务：id={task_id} task_no={picked['task_no']} status={picked['status']} assignee_id={picked['assignee_id']}\n"
            f"- 事件：id={event_id} event_no={picked['event_no']} status={picked['event_status']}\n"
            f"- 承接账号：{username}（post，area_id={expected_area}）；值守人：{staff_name}（staff id={staff_id}，"
            f"area_id={picked['staff_area_id']}）\n"
            f"- accepted_at={picked['accepted_at']} started_at={picked['started_at']}",
        )

        # ---- 登录岗位账号 P ----
        resp_login = client.post("/auth/login", json={"username": username, "password": "Post@123"})
        body_login = resp_login.json() if resp_login.content else {}
        token = _get(body_login, "data", "token")
        user_info = _get(body_login, "data", "user", default={}) or {}
        headers_p = {"Authorization": f"Bearer {token}"}
        rec.note(
            f"登录 {username}",
            f"- 响应：HTTP {resp_login.status_code} code={body_login.get('code')} "
            f"user=`{json.dumps(user_info, ensure_ascii=False)}`",
        )
        if not rec.check(
            f"{username} 登录 HTTP 200 / code == 0 / token 非空 / accountType=post / areaId={expected_area}",
            resp_login.status_code == 200
            and body_login.get("code") == 0
            and isinstance(token, str)
            and bool(token)
            and user_info.get("accountType") == "post"
            and user_info.get("areaId") == expected_area,
            f"status={resp_login.status_code} body={resp_login.text[:500]}",
        ):
            return

        # ---- 执行前基准 ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, status, handler_staff_id, accepted_at, started_at FROM disposal_task WHERE id=%s",
                (task_id,),
            )
            task_before = cur.fetchone()
            cur.execute("SELECT id, status FROM event WHERE id=%s", (event_id,))
            event_before = cur.fetchone()
            cur.execute("SELECT id, name, area_id, enabled FROM staff WHERE id=%s", (staff_id,))
            staff_row = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM task_progress")
            tp_row = cur.fetchone()
            progress_count_before, progress_max_before = int(tp_row["c"]), int(tp_row["m"])
            cur.execute("SELECT COUNT(*) AS c FROM task_progress WHERE task_id=%s", (task_id,))
            task_progress_before = int(cur.fetchone()["c"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
            log_row = cur.fetchone()
            log_count_before, log_max_before = int(log_row["c"]), int(log_row["m"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM disposal_task")
            task_all_row = cur.fetchone()
            task_count_before, task_max_before = int(task_all_row["c"]), int(task_all_row["m"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM event_review")
            rv_row = cur.fetchone()
            review_count_before, review_max_before = int(rv_row["c"]), int(rv_row["m"])

        rec.note(
            "执行前数据库基准",
            f"- 任务 {task_id}：`{json.dumps(task_before, ensure_ascii=False, default=str)}`\n"
            f"- 事件 {event_id}：`{json.dumps(event_before, ensure_ascii=False, default=str)}`\n"
            f"- 值守人：`{json.dumps(staff_row, ensure_ascii=False, default=str)}`\n"
            f"- 全局：task_progress={progress_count_before}/{progress_max_before} "
            f"system_log={log_count_before}/{log_max_before} "
            f"disposal_task={task_count_before}/{task_max_before} "
            f"event_review={review_count_before}/{review_max_before}",
        )
        rec.check(
            f"前置：任务 {task_id} 与事件 {event_id} 均为 processing、handler_staff_id == {staff_id}、值守人启用且同区域",
            task_before is not None
            and task_before["status"] == "processing"
            and event_before is not None
            and event_before["status"] == "processing"
            and int(task_before["handler_staff_id"]) == staff_id
            and staff_row is not None
            and int(staff_row["enabled"]) == 1
            and int(staff_row["area_id"]) == expected_area,
            f"task={task_before} event={event_before} staff={staff_row}",
        )

        # ---- 执行前任务详情 ----
        detail_before_resp = client.get(f"/tasks/{task_id}", headers=headers_p)
        detail_before_json = detail_before_resp.json() if detail_before_resp.content else {}
        detail_before = detail_before_json.get("data") or {}
        progress_before = detail_before.get("progress") or []
        feedbacks_before = detail_before.get("feedbacks") or []
        progress_len_before = len(progress_before)
        feedbacks_len_before = len(feedbacks_before)
        last_progress_before = progress_before[-1] if progress_before else {}
        rec.note(
            "执行前任务详情",
            f"- GET /tasks/{task_id} HTTP {detail_before_resp.status_code}\n"
            f"```json\n{json.dumps(detail_before_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            f"前置：详情 progress 非空（{progress_len_before} 条）且末条 action == note、feedbacks 数量 {feedbacks_len_before}",
            detail_before_resp.status_code == 200
            and detail_before_json.get("code") == 0
            and progress_len_before > 0
            and last_progress_before.get("action") == "note"
            and progress_len_before == task_progress_before,
            f"progress={progress_before} feedbacks={feedbacks_before}",
        )

        # ---- 连续两次重复接单 ----
        req_body = {"staffId": staff_id}
        attempts = []
        for _ in range(2):
            resp = client.post(f"/tasks/{task_id}/accept", json=req_body, headers=headers_p)
            body = resp.json() if resp.content else {}
            attempts.append((resp.status_code, body, resp.text[:400]))
        rec.note(
            "连续两次 POST /accept 响应",
            f"- 请求：`POST {BASE}/tasks/{task_id}/accept` body=`{json.dumps(req_body, ensure_ascii=False)}`（连续两次）\n"
            f"- 第 1 次：HTTP {attempts[0][0]} body=`{json.dumps(attempts[0][1], ensure_ascii=False)}`\n"
            f"- 第 2 次：HTTP {attempts[1][0]} body=`{json.dumps(attempts[1][1], ensure_ascii=False)}`",
        )
        for idx in (1, 2):
            status_code, body, raw = attempts[idx - 1]
            rec.check(
                f"第 {idx} 次 accept：HTTP 409 / code == 40901 / message == 该任务状态已变更 / data.status == processing",
                status_code == 409
                and body.get("code") == 40901
                and body.get("message") == "该任务状态已变更"
                and isinstance(body.get("data"), dict)
                and body["data"].get("status") == "processing",
                f"status={status_code} body={raw}",
            )

        # ---- 详情查询 ----
        resp_detail = client.get(f"/tasks/{task_id}", headers=headers_p)
        detail_json = resp_detail.json() if resp_detail.content else {}
        detail = detail_json.get("data") or {}
        progress_after = detail.get("progress") or []
        feedbacks_after = detail.get("feedbacks") or []
        rec.note(
            "重复接单后任务详情",
            f"- GET /tasks/{task_id}（{username} token）HTTP {resp_detail.status_code}\n"
            f"```json\n{json.dumps(detail_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "详情：HTTP 200 / code == 0 / status == processing / statusLabel == 处理中 / event.eventStatus == processing",
            resp_detail.status_code == 200
            and detail_json.get("code") == 0
            and detail.get("status") == "processing"
            and detail.get("statusLabel") == "处理中"
            and _get(detail, "event", "eventStatus") == "processing",
            f"status={resp_detail.status_code} detail={ {k: detail.get(k) for k in ('status', 'statusLabel', 'event')} }",
        )
        accepted_at_resp = _parse_iso(detail.get("acceptedAt"))
        accepted_at_db = task_before.get("accepted_at") if task_before else None
        rec.check(
            f"详情：handlerStaffId == {staff_id} / handlerStaffName == {staff_name} / acceptedAt 非空且与执行前一致 / finishedAt == null",
            detail.get("handlerStaffId") == staff_id
            and detail.get("handlerStaffName") == staff_name
            and isinstance(detail.get("acceptedAt"), str)
            and accepted_at_resp is not None
            and accepted_at_resp.tzinfo is not None
            and accepted_at_db is not None
            and abs((accepted_at_resp.replace(tzinfo=None) - accepted_at_db).total_seconds()) < 2
            and detail.get("finishedAt") is None,
            f"handlerStaffId={detail.get('handlerStaffId')} handlerStaffName={detail.get('handlerStaffName')} "
            f"acceptedAt={detail.get('acceptedAt')} db={accepted_at_db} finishedAt={detail.get('finishedAt')}",
        )
        rec.check(
            f"详情：progress 数量仍为 {progress_len_before}（末条 action == note）、feedbacks 数量仍为 {feedbacks_len_before}",
            len(progress_after) == progress_len_before
            and len(feedbacks_after) == feedbacks_len_before
            and bool(progress_after)
            and progress_after[-1].get("action") == "note",
            f"progress={progress_after} feedbacks={feedbacks_after}",
        )

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, status, handler_staff_id, accepted_at, started_at FROM disposal_task WHERE id=%s",
                (task_id,),
            )
            task_after = cur.fetchone()
            cur.execute("SELECT id, status FROM event WHERE id=%s", (event_id,))
            event_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM task_progress")
            tp_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM task_progress WHERE task_id=%s", (task_id,))
            task_progress_after = int(cur.fetchone()["c"])
            cur.execute("SELECT id, task_id, action FROM task_progress WHERE task_id=%s ORDER BY id DESC LIMIT 1", (task_id,))
            last_progress_row = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
            log_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM disposal_task")
            task_all_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM event_review")
            rv_after = cur.fetchone()
        rec.note(
            "重复接单后数据库",
            f"- 任务 {task_id}：`{json.dumps(task_after, ensure_ascii=False, default=str)}`\n"
            f"- 事件 {event_id}：`{json.dumps(event_after, ensure_ascii=False, default=str)}`\n"
            f"- 任务 {task_id} progress 行数：{task_progress_before} → {task_progress_after}（末行 {last_progress_row}）\n"
            f"- 全局：task_progress {progress_count_before}/{progress_max_before} → {tp_after}；"
            f"system_log {log_count_before}/{log_max_before} → {log_after}；"
            f"disposal_task {task_count_before}/{task_max_before} → {task_all_after}；"
            f"event_review {review_count_before}/{review_max_before} → {rv_after}",
        )
        rec.check(
            f"库：任务 {task_id} status == processing / handler_staff_id == {staff_id} / accepted_at、started_at 与执行前一致；事件 {event_id} status == processing",
            task_after is not None
            and task_after["status"] == "processing"
            and int(task_after["handler_staff_id"]) == staff_id
            and task_after["accepted_at"] == task_before["accepted_at"]
            and task_after["started_at"] == task_before["started_at"]
            and event_after is not None
            and event_after["status"] == "processing",
            f"task_before={task_before} task_after={task_after} event_after={event_after}",
        )
        rec.check(
            f"库：任务 {task_id} progress 行数不变（{task_progress_before}，末条仍为 note、无新增 accept）且全局 task_progress 总数与最大 id 不变",
            task_progress_after == task_progress_before
            and last_progress_row is not None
            and last_progress_row.get("action") == "note"
            and int(tp_after["c"]) == progress_count_before
            and int(tp_after["m"]) == progress_max_before,
            f"task_progress={task_progress_after} last={last_progress_row} after={tp_after}",
        )
        rec.check(
            "库：system_log / disposal_task / event_review 总数与最大 id 均不变",
            int(log_after["c"]) == log_count_before
            and int(log_after["m"]) == log_max_before
            and int(task_all_after["c"]) == task_count_before
            and int(task_all_after["m"]) == task_max_before
            and int(rv_after["c"]) == review_count_before
            and int(rv_after["m"]) == review_max_before,
            f"log={log_after} task={task_all_after} review={rv_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-11-04 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
