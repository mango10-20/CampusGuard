r"""TC-11-02 缺 staffId / 选人不合规接单：返回 40001 且不落库。

岗位账号 P 对本区域承接的 pending_accept 任务提交 POST /api/v1/tasks/{id}/accept，
分别测试缺 staffId（{}）、staffId 为 null、他区人员、不存在人员、已停用人员：
均返回 HTTP 400 / code 40001，任务与事件保持 pending_accept，不产生 task_progress
与 system_log，任务详情保持原样。

前置：优先复用库中已存在的 pending_accept 任务（run_all 顺序执行时 TC-04-01 为
区域 2 post-lab 建立的待接收任务）；基线无此类任务时，由 admin 复核 valid 自动派发
一条 pending 事件建立。

断言来源：openspec/specs/task-dispatch/spec.md「接单 / 岗位账号选人不符合要求返回
40001」Scenario、docs/04 §6 任务端点、docs/05 §2、tests/CASES.md TC-11-02。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-11-02.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-11-02_{RUN_TS}.md"

MISSING_MSG = "参数校验失败：请选择值守人"
INVALID_MSG = "参数校验失败：值守人不属于当前区域或已停用"
NONEXISTENT_STAFF_ID = 999999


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
            f"# TC-11-02 执行报告 {RUN_TS}",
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


def _counts(conn):
    with conn.cursor() as cur:
        out = {}
        for table in ("disposal_task", "task_progress", "system_log", "event_review"):
            cur.execute(f"SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM {table}")
            row = cur.fetchone()
            out[table] = (int(row["c"]), int(row["m"]))
        return out


def test_TC_11_02_accept_invalid_staff_id():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-11-02.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    disabled_staff_id = None
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)

        # ---- 登录 admin（用于必要时复核 valid 建立待接收任务）----
        resp_ad = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        body_ad = resp_ad.json() if resp_ad.content else {}
        token_ad = _get(body_ad, "data", "token")
        headers_ad = {"Authorization": f"Bearer {token_ad}"}
        rec.note(
            "登录 admin",
            f"- 响应：HTTP {resp_ad.status_code} code={body_ad.get('code')} token={'有' if token_ad else '无'}",
        )
        if not rec.check(
            "admin 登录 HTTP 200 / code == 0 / token 非空",
            resp_ad.status_code == 200 and body_ad.get("code") == 0 and isinstance(token_ad, str) and token_ad,
            f"status={resp_ad.status_code} body={resp_ad.text[:500]}",
        ):
            return

        # ---- 前置：选取或建立 pending_accept 任务 ----
        task_query = (
            "SELECT t.id, t.task_no, t.event_id, t.status, t.assignee_id, t.handler_staff_id, "
            "t.accepted_at, t.started_at, t.submitted_at, t.finished_at, "
            "e.event_no, e.status AS event_status, "
            "u.id AS user_id, u.username, u.account_type, u.area_id AS user_area_id, "
            "c.id AS camera_id, c.name AS camera_name, c.area_id AS camera_area_id, a.name AS area_name "
            "FROM disposal_task t "
            "JOIN event e ON e.id = t.event_id "
            "JOIN user u ON u.id = t.assignee_id "
            "LEFT JOIN camera c ON c.id = e.camera_id "
            "LEFT JOIN area a ON a.id = c.area_id "
            "WHERE t.status='pending_accept' AND e.status='pending_accept' "
            "AND u.account_type='post' AND u.status=1 AND u.deleted_at IS NULL "
            "AND a.enabled=1 "
            "AND EXISTS (SELECT 1 FROM staff s WHERE s.area_id = c.area_id AND s.enabled = 1) "
            "ORDER BY t.id LIMIT 1"
        )
        with conn.cursor() as cur:
            cur.execute(task_query)
            task = cur.fetchone()
        setup_path = "复用已有 pending_accept 任务"
        if task is None:
            setup_path = "admin 复核 valid 自动派发建立"
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT e.id AS event_id, e.event_no, e.event_type, c.id AS camera_id, c.name AS camera_name, "
                    "c.area_id, a.name AS area_name, u.id AS user_id, u.username "
                    "FROM event e "
                    "JOIN camera c ON c.id = e.camera_id "
                    "JOIN area a ON a.id = c.area_id AND a.enabled = 1 "
                    "JOIN user u ON u.area_id = a.id AND u.account_type = 'post' AND u.status = 1 AND u.deleted_at IS NULL "
                    "WHERE e.status='pending' "
                    "AND NOT EXISTS (SELECT 1 FROM disposal_task dt WHERE dt.event_id = e.id) "
                    "ORDER BY e.id LIMIT 1"
                )
                candidate = cur.fetchone()
            rec.note(
                "前置：库中无可用 pending_accept 任务，改用复核 valid 自动派发",
                f"- 候选事件：`{json.dumps(candidate, ensure_ascii=False, default=str)}`",
            )
            if not rec.check(
                "前置：存在区域启用、有启用岗位账号且无任务的 pending 事件",
                candidate is not None,
                f"candidate={candidate}",
            ):
                return
            review_resp = client.post(
                f"/events/{candidate['event_id']}/review",
                json={"result": "valid"},
                headers=headers_ad,
            )
            review_body = review_resp.json() if review_resp.content else {}
            rec.note(
                "前置复核请求与响应",
                f"- 请求：`POST {BASE}/events/{candidate['event_id']}/review` body=`{{\"result\":\"valid\"}}`\n"
                f"- 响应：HTTP {review_resp.status_code}\n```json\n"
                f"{json.dumps(review_body, ensure_ascii=False, indent=2)}\n```",
            )
            rec.check(
                "前置：admin 复核 valid 返回 HTTP 200 / code == 0",
                review_resp.status_code == 200 and review_body.get("code") == 0,
                f"status={review_resp.status_code} body={review_resp.text[:500]}",
            )
            with conn.cursor() as cur:
                cur.execute(task_query)
                task = cur.fetchone()

        rec.note(
            "前置：目标任务与承接账号",
            f"- 建立方式：{setup_path}\n"
            f"- 任务与账号行：`{json.dumps(task, ensure_ascii=False, default=str)}`",
        )
        if not rec.check(
            "前置：存在 pending_accept 任务且事件 pending_accept、承接账号为本区域启用岗位账号、本区有启用人员",
            task is not None
            and task["status"] == "pending_accept"
            and task["event_status"] == "pending_accept"
            and task["account_type"] == "post"
            and task["user_area_id"] == task["camera_area_id"],
            f"task={task}",
        ):
            return
        task_id = int(task["id"])
        event_id = int(task["event_id"])
        post_username = task["username"]
        area_id = int(task["camera_area_id"])
        area_name = task["area_name"]

        # ---- 登录岗位账号 P ----
        resp_p = client.post("/auth/login", json={"username": post_username, "password": "Post@123"})
        body_p = resp_p.json() if resp_p.content else {}
        token_p = _get(body_p, "data", "token")
        user_p = _get(body_p, "data", "user", default={}) or {}
        headers_p = {"Authorization": f"Bearer {token_p}"}
        rec.note(
            f"登录岗位账号 {post_username}",
            f"- 响应：HTTP {resp_p.status_code} code={body_p.get('code')} user=`{json.dumps(user_p, ensure_ascii=False)}`",
        )
        if not rec.check(
            f"{post_username} 登录 HTTP 200 / code == 0 / 为岗位账号且 areaId == {area_id}",
            resp_p.status_code == 200
            and body_p.get("code") == 0
            and isinstance(token_p, str)
            and bool(token_p)
            and user_p.get("accountType") == "post"
            and user_p.get("areaId") == area_id,
            f"status={resp_p.status_code} body={resp_p.text[:500]}",
        ):
            return

        # ---- 选人夹具：本区启用人员 S、他区启用人员 O、不存在 id ----
        with conn.cursor() as cur:
            cur.execute("SELECT id, name, area_id, enabled FROM staff WHERE area_id=%s AND enabled=1 ORDER BY id LIMIT 1", (area_id,))
            staff_in = cur.fetchone()
            cur.execute("SELECT id, name, area_id, enabled FROM staff WHERE area_id<>%s AND enabled=1 ORDER BY id LIMIT 1", (area_id,))
            staff_other = cur.fetchone()
            cur.execute("SELECT id, name, area_id, enabled FROM staff WHERE id=%s", (NONEXISTENT_STAFF_ID,))
            staff_none = cur.fetchone()
        rec.note(
            "选人夹具",
            f"- 本区启用人员 S：`{json.dumps(staff_in, ensure_ascii=False, default=str)}`\n"
            f"- 他区启用人员 O：`{json.dumps(staff_other, ensure_ascii=False, default=str)}`\n"
            f"- 不存在人员 {NONEXISTENT_STAFF_ID}：`{json.dumps(staff_none, ensure_ascii=False, default=str)}`",
        )
        if not rec.check(
            "前置：本区存在启用人员 S、存在他区启用人员 O、id 999999 不存在",
            staff_in is not None and int(staff_in["area_id"]) == area_id
            and staff_other is not None and int(staff_other["area_id"]) != area_id
            and staff_none is None,
            f"S={staff_in} O={staff_other} none={staff_none}",
        ):
            return
        staff_in_id = int(staff_in["id"])
        staff_other_id = int(staff_other["id"])

        # ---- 执行前基线 ----
        before_counts = _counts(conn)
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, status, handler_staff_id, accepted_at, started_at, submitted_at, finished_at "
                "FROM disposal_task WHERE id=%s",
                (task_id,),
            )
            task_before = cur.fetchone()
            cur.execute("SELECT id, status FROM event WHERE id=%s", (event_id,))
            event_before = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM task_progress WHERE task_id=%s", (task_id,))
            task_progress_before = int(cur.fetchone()["c"])
        rec.note(
            "执行前基线",
            f"- 任务 {task_id}：`{json.dumps(task_before, ensure_ascii=False, default=str)}`\n"
            f"- 事件 {event_id}：`{json.dumps(event_before, ensure_ascii=False, default=str)}`\n"
            f"- 任务进度行数：{task_progress_before}\n"
            f"- 全局计数(count,max)：`{json.dumps(before_counts, ensure_ascii=False)}`",
        )

        # ---- 5 组非法请求 ----
        def attempt(label, body, expected_msg):
            resp = client.post(f"/tasks/{task_id}/accept", json=body, headers=headers_p)
            rj = resp.json() if resp.content else {}
            rec.note(
                f"接单请求：{label}",
                f"- 请求：`POST {BASE}/tasks/{task_id}/accept` body=`{json.dumps(body, ensure_ascii=False)}`\n"
                f"- 响应：HTTP {resp.status_code}\n```json\n{json.dumps(rj, ensure_ascii=False, indent=2)}\n```",
            )
            rec.check(
                f"[{label}] HTTP 400",
                resp.status_code == 400,
                f"status={resp.status_code} body={resp.text[:500]}",
            )
            rec.check(
                f"[{label}] code == 40001",
                rj.get("code") == 40001,
                f"code={rj.get('code')} message={rj.get('message')}",
            )
            rec.check(
                f"[{label}] message == {expected_msg}",
                rj.get("message") == expected_msg,
                f"message={rj.get('message')!r}",
            )
            rec.check(
                f"[{label}] data == null",
                "data" in rj and rj.get("data") is None,
                f"data={rj.get('data')!r}",
            )
            after = _counts(conn)
            rec.check(
                f"[{label}] task_progress 总数与最大 id 不变",
                after["task_progress"] == before_counts["task_progress"],
                f"before={before_counts['task_progress']} after={after['task_progress']}",
            )
            rec.check(
                f"[{label}] system_log 总数与最大 id 不变",
                after["system_log"] == before_counts["system_log"],
                f"before={before_counts['system_log']} after={after['system_log']}",
            )

        # (a) 缺 staffId
        attempt("缺 staffId（{}）", {}, MISSING_MSG)
        # (b) staffId 显式 null
        attempt("staffId=null", {"staffId": None}, MISSING_MSG)
        # (c) 他区启用人员
        attempt(f"他区人员 staffId={staff_other_id}", {"staffId": staff_other_id}, INVALID_MSG)
        # (d) 不存在人员
        attempt(f"不存在人员 staffId={NONEXISTENT_STAFF_ID}", {"staffId": NONEXISTENT_STAFF_ID}, INVALID_MSG)
        # (e) 本区已停用人员：临时停用 S
        with conn.cursor() as cur:
            cur.execute("UPDATE staff SET enabled=0 WHERE id=%s", (staff_in_id,))
            disable_rows = cur.rowcount
            cur.execute("SELECT id, enabled FROM staff WHERE id=%s", (staff_in_id,))
            staff_disabled = cur.fetchone()
        disabled_staff_id = staff_in_id
        rec.note(
            "停用本区人员 S",
            f"- `UPDATE staff SET enabled=0 WHERE id={staff_in_id}` 影响 {disable_rows} 行；当前 `{staff_disabled}`",
        )
        rec.check(
            "前置：本区人员 S 临时停用成功",
            disable_rows == 1 and staff_disabled is not None and int(staff_disabled["enabled"]) == 0,
            f"rows={disable_rows} row={staff_disabled}",
        )
        attempt(f"本区已停用人员 staffId={staff_in_id}", {"staffId": staff_in_id}, INVALID_MSG)
        with conn.cursor() as cur:
            cur.execute("UPDATE staff SET enabled=1 WHERE id=%s", (staff_in_id,))
            restore_rows = cur.rowcount
            cur.execute("SELECT id, enabled FROM staff WHERE id=%s", (staff_in_id,))
            staff_restored = cur.fetchone()
        disabled_staff_id = None
        rec.note(
            "恢复本区人员 S",
            f"- `UPDATE staff SET enabled=1 WHERE id={staff_in_id}` 影响 {restore_rows} 行；当前 `{staff_restored}`",
        )
        rec.check(
            "恢复本区人员 S enabled=1",
            restore_rows == 1 and staff_restored is not None and int(staff_restored["enabled"]) == 1,
            f"rows={restore_rows} row={staff_restored}",
        )

        # ---- 最终数据库断言 ----
        after_counts = _counts(conn)
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, status, handler_staff_id, accepted_at, started_at, submitted_at, finished_at "
                "FROM disposal_task WHERE id=%s",
                (task_id,),
            )
            task_after = cur.fetchone()
            cur.execute("SELECT id, status FROM event WHERE id=%s", (event_id,))
            event_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM task_progress WHERE task_id=%s", (task_id,))
            task_progress_after = int(cur.fetchone()["c"])
            cur.execute("SELECT id, action FROM task_progress WHERE task_id=%s ORDER BY id", (task_id,))
            task_progress_rows = cur.fetchall()
        rec.note(
            "最终数据库状态",
            f"- 任务 {task_id}：`{json.dumps(task_after, ensure_ascii=False, default=str)}`\n"
            f"- 事件 {event_id}：`{json.dumps(event_after, ensure_ascii=False, default=str)}`\n"
            f"- 任务进度行：`{json.dumps(task_progress_rows, ensure_ascii=False, default=str)}`\n"
            f"- 全局计数(count,max)：`{json.dumps(after_counts, ensure_ascii=False)}`",
        )
        rec.check(
            "disposal_task 总数与最大 id 不变",
            after_counts["disposal_task"] == before_counts["disposal_task"],
            f"before={before_counts['disposal_task']} after={after_counts['disposal_task']}",
        )
        rec.check(
            "任务仍为 pending_accept，handler_staff_id/accepted_at/started_at/submitted_at/finished_at 均为 NULL",
            task_after is not None
            and task_after["status"] == "pending_accept"
            and task_after["handler_staff_id"] is None
            and task_after["accepted_at"] is None
            and task_after["started_at"] is None
            and task_after["submitted_at"] is None
            and task_after["finished_at"] is None,
            f"task_after={task_after}",
        )
        rec.check(
            "事件仍为 pending_accept",
            event_after is not None and event_after["status"] == "pending_accept",
            f"event_after={event_after}",
        )
        rec.check(
            "任务进度行数不变",
            task_progress_after == task_progress_before,
            f"before={task_progress_before} after={task_progress_after}",
        )
        rec.check(
            "task_progress 总数与最大 id 不变",
            after_counts["task_progress"] == before_counts["task_progress"],
            f"before={before_counts['task_progress']} after={after_counts['task_progress']}",
        )
        rec.check(
            "system_log 总数与最大 id 不变",
            after_counts["system_log"] == before_counts["system_log"],
            f"before={before_counts['system_log']} after={after_counts['system_log']}",
        )
        rec.check(
            "event_review 总数与最大 id 不变",
            after_counts["event_review"] == before_counts["event_review"],
            f"before={before_counts['event_review']} after={after_counts['event_review']}",
        )

        # ---- 详情接口复核 ----
        detail_resp = client.get(f"/tasks/{task_id}", headers=headers_p)
        detail_json = detail_resp.json() if detail_resp.content else {}
        data = detail_json.get("data") or {}
        progress = data.get("progress") or []
        rec.note(
            "任务详情响应",
            f"- 请求：`GET {BASE}/tasks/{task_id}`（{post_username} token）\n"
            f"- 响应：HTTP {detail_resp.status_code}\n```json\n"
            f"{json.dumps(detail_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "GET /tasks/{id} HTTP 200 / code == 0",
            detail_resp.status_code == 200 and detail_json.get("code") == 0,
            f"status={detail_resp.status_code} body={detail_resp.text[:500]}",
        )
        rec.check(
            "详情 status=pending_accept / statusLabel=待接收 / handlerStaffId=null / handlerStaffName=null / acceptedAt=null",
            data.get("status") == "pending_accept"
            and data.get("statusLabel") == "待接收"
            and data.get("handlerStaffId") is None
            and data.get("handlerStaffName") is None
            and data.get("acceptedAt") is None,
            f"status={data.get('status')} label={data.get('statusLabel')} "
            f"handler={data.get('handlerStaffId')}/{data.get('handlerStaffName')} acceptedAt={data.get('acceptedAt')}",
        )
        rec.check(
            "详情 event.eventStatus == pending_accept",
            _get(data, "event", "eventStatus") == "pending_accept",
            f"event={data.get('event')}",
        )
        rec.check(
            "详情 progress 仍 1 条且 action == create、feedbacks == []",
            len(progress) == 1 and progress[0].get("action") == "create" and data.get("feedbacks") == [],
            f"progress={progress} feedbacks={data.get('feedbacks')}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if disabled_staff_id is not None and conn is not None:
            try:
                with conn.cursor() as cur:
                    cur.execute("UPDATE staff SET enabled=1 WHERE id=%s", (disabled_staff_id,))
            except Exception:
                pass
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-11-02 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
