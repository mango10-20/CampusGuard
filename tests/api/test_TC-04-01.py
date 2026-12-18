"""TC-04-01 复核有效且路由命中（端到端接口测试，打真实 :8000）。

断言来源：openspec/specs/event-review/spec.md「复核有效自动派发 / 命中区域岗位账号自动生成任务」、
「复核请求校验与选人约束 / 个人账号复核不传 staffId」、docs/05 §1.2/§1.3/§1.8、
docs/course/测试用例表.md TC-04-01。

运行：
    D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-04-01.py -q
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx
import pymysql

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://127.0.0.1:8000/api/v1"
REPORT_DIR = ROOT / "tests" / "reports"
RUN_TS = datetime.now().strftime("%Y%m%d_%H%M%S")
REPORT_PATH = REPORT_DIR / f"run_TC-04-01_{RUN_TS}.md"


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
            f"# TC-04-01 执行报告 {RUN_TS}",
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


def test_TC_04_01_valid_and_routed():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-04-01.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
        started_utc = datetime.now(timezone.utc)

        # ---- 登录 admin ----
        login_body = {"username": "admin", "password": "Admin@123"}
        login_resp = client.post("/auth/login", json=login_body)
        login_json = login_resp.json() if login_resp.content else {}
        token = _get(login_json, "data", "token")
        rec.note(
            "登录 admin",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(login_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {login_resp.status_code} code={login_json.get('code')} token={'有' if token else '无'}",
        )
        if not rec.check("admin 登录 HTTP 200 且 code=0 且有 token",
                         login_resp.status_code == 200 and login_json.get("code") == 0 and bool(token),
                         f"status={login_resp.status_code} body={login_resp.text[:500]}"):
            return
        headers = {"Authorization": f"Bearer {token}"}

        # ---- 数据库连接与目标事件前置查询 ----
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute(
                "SELECT e.id, e.event_no, e.event_type, e.event_level, e.status, "
                "c.id AS camera_id, c.code AS camera_code, c.area_id, a.name AS area_name "
                "FROM event e JOIN camera c ON c.id = e.camera_id JOIN area a ON a.id = c.area_id "
                "WHERE e.status='pending' AND c.code='CAM-02' AND e.event_type='smoke' AND e.event_level='high' "
                "ORDER BY e.id LIMIT 1"
            )
            target = cur.fetchone()
        rec.note("目标事件前置查询",
                 f"- 查询：CAM-02（实验楼）status=pending event_type=smoke event_level=high\n"
                 f"- 结果：`{json.dumps(target, ensure_ascii=False, default=str)}`")
        if not rec.check("前置：存在 CAM-02（实验楼）high 级 smoke 待复核事件",
                         target is not None and target["area_name"] == "实验楼",
                         f"target={target}"):
            return
        event_id = target["id"]

        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, staff_id, real_name FROM user WHERE username='admin' AND account_type='personal'"
            )
            admin_row = cur.fetchone()
            cur.execute(
                "SELECT id, real_name, area_id, status FROM user "
                "WHERE username='post-lab' AND account_type='post'"
            )
            post_row = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task WHERE event_id=%s", (event_id,))
            task_before = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM event_review WHERE event_id=%s", (event_id,))
            review_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM disposal_task")
            max_task_id = cur.fetchone()["m"]
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM task_progress")
            max_progress_id = cur.fetchone()["m"]
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM event_review")
            max_review_id = cur.fetchone()["m"]
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM system_log")
            max_log_id = cur.fetchone()["m"]

        rec.note(
            "操作人与派发目标",
            f"- admin：`{json.dumps(admin_row, ensure_ascii=False, default=str)}`\n"
            f"- post-lab：`{json.dumps(post_row, ensure_ascii=False, default=str)}`\n"
            f"- 复核前计数：disposal_task={task_before} event_review={review_before}；"
            f"max id：task={max_task_id} progress={max_progress_id} review={max_review_id} log={max_log_id}",
        )

        # ---- 提交复核 valid ----
        review_req_body = {"result": "valid"}
        review_url = f"{BASE}/events/{event_id}/review"
        resp = client.post(f"/events/{event_id}/review", json=review_req_body, headers=headers)
        started_utc_after = datetime.now(timezone.utc)
        resp_json = resp.json() if resp.content else {}
        rec.note(
            "复核请求与响应",
            f"- 请求：`POST {review_url}` headers=`Authorization: Bearer <token>` "
            f"body=`{json.dumps(review_req_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp.status_code}\n```json\n{json.dumps(resp_json, ensure_ascii=False, indent=2)}\n```",
        )

        # ---- HTTP 断言 ----
        rec.check("HTTP 200", resp.status_code == 200,
                  f"status={resp.status_code} body={resp.text[:800]}")
        rec.check("code == 0", resp_json.get("code") == 0,
                  f"code={resp_json.get('code')} message={resp_json.get('message')}")
        data = resp_json.get("data") or {}
        dispatch = data.get("dispatch") or {}
        rec.check("data.eventId == 事件 id", data.get("eventId") == event_id,
                  f"eventId={data.get('eventId')} expected={event_id}")
        rec.check("data.status == pending_accept", data.get("status") == "pending_accept",
                  f"status={data.get('status')}")
        rec.check("data.dispatch.dispatched == true", dispatch.get("dispatched") is True,
                  f"dispatched={dispatch.get('dispatched')}")
        rec.check("dispatch.assigneeId == post-lab user id (3)",
                  dispatch.get("assigneeId") == 3 and dispatch.get("assigneeId") == post_row["id"],
                  f"assigneeId={dispatch.get('assigneeId')} postRow={post_row}")
        rec.check("dispatch.assigneeName == 实验楼保安亭",
                  dispatch.get("assigneeName") == "实验楼保安亭",
                  f"assigneeName={dispatch.get('assigneeName')}")
        rec.check("dispatch.areaName == 实验楼", dispatch.get("areaName") == "实验楼",
                  f"areaName={dispatch.get('areaName')}")
        task_no = dispatch.get("taskNo")
        rec.check("dispatch.taskNo 匹配 ^TK-\\d{8}-\\d{4}$",
                  isinstance(task_no, str) and re.match(r"^TK-\d{8}-\d{4}$", task_no) is not None,
                  f"taskNo={task_no}")
        deadline_raw = dispatch.get("deadline")
        deadline_dt = None
        deadline_parse_ok = False
        if isinstance(deadline_raw, str):
            try:
                deadline_dt = datetime.fromisoformat(deadline_raw.replace("Z", "+00:00"))
                deadline_parse_ok = deadline_dt.tzinfo is not None
            except ValueError:
                deadline_parse_ok = False
        rec.check("dispatch.deadline 为带时区 ISO 时间", deadline_parse_ok,
                  f"deadline={deadline_raw}")
        if deadline_parse_ok:
            d_utc = deadline_dt.astimezone(timezone.utc)
            low = started_utc + timedelta(minutes=30) - timedelta(seconds=120)
            high = started_utc_after + timedelta(minutes=30) + timedelta(seconds=120)
            rec.check("deadline 约为派发时刻 +30 分钟（±120s）", low <= d_utc <= high,
                      f"deadline_utc={d_utc.isoformat()} window=[{low.isoformat()}, {high.isoformat()}]")
        else:
            rec.check("deadline 约为派发时刻 +30 分钟（±120s）", False, "deadline 无法解析")

        # ---- 数据库断言 ----
        task_id = dispatch.get("taskId")
        with conn.cursor() as cur:
            cur.execute("SELECT status FROM event WHERE id=%s", (event_id,))
            ev_after = cur.fetchone()
            cur.execute("SELECT * FROM disposal_task WHERE event_id=%s ORDER BY id", (event_id,))
            tasks_after = cur.fetchall()
            task_row = None
            if task_id is not None:
                cur.execute("SELECT * FROM disposal_task WHERE id=%s", (task_id,))
                task_row = cur.fetchone()
            cur.execute(
                "SELECT * FROM task_progress WHERE task_id=%s AND id>%s ORDER BY id",
                (task_id if task_id is not None else -1, max_progress_id),
            )
            progress_rows = cur.fetchall()
            cur.execute(
                "SELECT * FROM event_review WHERE event_id=%s AND id>%s ORDER BY id",
                (event_id, max_review_id),
            )
            review_rows = cur.fetchall()
            cur.execute(
                "SELECT * FROM system_log WHERE id>%s AND module='event' AND action='event.review' "
                "AND target_type='event' AND target_id=%s ORDER BY id",
                (max_log_id, str(event_id)),
            )
            log_rows = cur.fetchall()

        rec.note(
            "数据库落库结果",
            f"- event.status：`{json.dumps(ev_after, ensure_ascii=False, default=str)}`\n"
            f"- 该事件全部 disposal_task：`{json.dumps(tasks_after, ensure_ascii=False, default=str)}`\n"
            f"- 新增 task_progress：`{json.dumps(progress_rows, ensure_ascii=False, default=str)}`\n"
            f"- 新增 event_review：`{json.dumps(review_rows, ensure_ascii=False, default=str)}`\n"
            f"- 新增 system_log(event.review)：`{json.dumps(log_rows, ensure_ascii=False, default=str)}`",
        )

        rec.check("库中 event.status == pending_accept",
                  ev_after is not None and ev_after["status"] == "pending_accept",
                  f"ev_after={ev_after}")
        rec.check("该事件新增 1 行 disposal_task",
                  len(tasks_after) == task_before + 1,
                  f"before={task_before} after={len(tasks_after)}")
        rec.check("disposal_task 存在且 id == dispatch.taskId",
                  task_row is not None and task_row["id"] == task_id,
                  f"task_id={task_id} task_row={task_row}")
        if task_row:
            rec.check("disposal_task.status == pending_accept",
                      task_row["status"] == "pending_accept", f"status={task_row['status']}")
            rec.check("disposal_task.title == 实验楼 B204 化学实验室 烟雾核查",
                      task_row["title"] == "实验楼 B204 化学实验室 烟雾核查",
                      f"title={task_row['title']}")
            rec.check("disposal_task.priority == high",
                      task_row["priority"] == "high", f"priority={task_row['priority']}")
            rec.check("disposal_task.assigner_id == admin user id (1)",
                      task_row["assigner_id"] == 1 and task_row["assigner_id"] == admin_row["id"],
                      f"assigner_id={task_row['assigner_id']} admin_id={admin_row['id']}")
            rec.check("disposal_task.assignee_id == post-lab user id (3)",
                      task_row["assignee_id"] == 3 and task_row["assignee_id"] == post_row["id"],
                      f"assignee_id={task_row['assignee_id']} post_row={post_row}")
        else:
            rec.check("disposal_task.status == pending_accept", False, "task_row 不存在")
            rec.check("disposal_task.title == 实验楼 B204 化学实验室 烟雾核查", False, "task_row 不存在")
            rec.check("disposal_task.priority == high", False, "task_row 不存在")
            rec.check("disposal_task.assigner_id == admin user id (1)", False, "task_row 不存在")
            rec.check("disposal_task.assignee_id == post-lab user id (3)", False, "task_row 不存在")

        create_rows = [r for r in progress_rows if r["action"] == "create"]
        rec.check("新增 task_progress 一行 action=create",
                  len(progress_rows) == 1 and len(create_rows) == 1,
                  f"progress_rows={progress_rows}")
        rec.check("新增 event_review 一行且 result=valid / review_type=initial",
                  len(review_rows) == 1 and review_rows[0]["result"] == "valid"
                  and review_rows[0]["review_type"] == "initial",
                  f"review_rows={review_rows}")
        if len(review_rows) == 1:
            rv = review_rows[0]
            rec.check("event_review.reviewer_id == admin user id (1)", rv["reviewer_id"] == 1,
                      f"reviewer_id={rv['reviewer_id']}")
            rec.check("event_review.staff_id == null（admin 未绑定自然人）", rv["staff_id"] is None,
                      f"staff_id={rv['staff_id']}")
        else:
            rec.check("event_review.reviewer_id == admin user id (1)", False, f"review_rows={review_rows}")
            rec.check("event_review.staff_id == null（admin 未绑定自然人）", False, f"review_rows={review_rows}")

        log_ok = False
        log_detail = ""
        if len(log_rows) == 1:
            detail = log_rows[0]["detail"]
            if isinstance(detail, (bytes, bytearray)):
                detail = detail.decode("utf-8", errors="replace")
            if isinstance(detail, str):
                try:
                    detail_obj = json.loads(detail)
                except json.JSONDecodeError:
                    detail_obj = {}
            else:
                detail_obj = detail or {}
            log_ok = (log_rows[0]["module"] == "event" and log_rows[0]["action"] == "event.review"
                      and detail_obj.get("fromStatus") == "pending"
                      and detail_obj.get("toStatus") == "pending_accept")
            log_detail = f"log={log_rows[0]} parsed_detail={detail_obj}"
        else:
            log_detail = f"log_rows={log_rows}"
        rec.check("system_log 新增 event.review 且 detail 含 fromStatus=pending → toStatus=pending_accept",
                  log_ok, log_detail)

        # ---- 详情接口复核 ----
        detail_resp = client.get(f"/events/{event_id}", headers=headers)
        detail_json = detail_resp.json() if detail_resp.content else {}
        rec.check("GET /events/{id} 返回 status == pending_accept",
                  detail_resp.status_code == 200 and _get(detail_json, "data", "status") == "pending_accept",
                  f"HTTP {detail_resp.status_code} data.status={_get(detail_json, 'data', 'status')} "
                  f"body={detail_resp.text[:500]}")
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-04-01 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
