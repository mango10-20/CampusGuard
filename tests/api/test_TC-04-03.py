"""TC-04-03 岗位账号已停用：复核有效落 pending_dispatch，不派给停用账号。

断言来源：openspec/specs/event-review/spec.md「待派发分支与路由原因」Requirement 与
「区域无启用岗位账号落待派发」Scenario（本次使用 CAM-03/区域 3 与 TC-04-02 的 CAM-06/区域 6 隔离）、
docs/05 §1.2 T2 / §1.3、docs/course/测试用例表.md TC-04-03。

运行：
    D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-04-03.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-04-03_{RUN_TS}.md"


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
            f"# TC-04-03 执行报告 {RUN_TS}",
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


def test_TC_04_03_disabled_post_account():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-04-03.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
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

        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)

        # ---- 前置：区域 3 启用、post-dorm 存在，停用 post-dorm ----
        with conn.cursor() as cur:
            cur.execute("SELECT id, code, name, enabled FROM area WHERE id=3")
            area_row = cur.fetchone()
            cur.execute(
                "SELECT id, username, account_type, area_id, status, real_name FROM user WHERE username='post-dorm'"
            )
            post_before = cur.fetchone()
            cur.execute(
                "SELECT e.id, e.event_no, e.event_type, e.event_level, e.status, "
                "c.id AS camera_id, c.code AS camera_code, c.area_id, a.name AS area_name "
                "FROM event e JOIN camera c ON c.id = e.camera_id JOIN area a ON a.id = c.area_id "
                "WHERE e.status='pending' AND c.code='CAM-03' ORDER BY e.id LIMIT 1"
            )
            target = cur.fetchone()
            cur.execute(
                "SELECT COUNT(*) AS c FROM disposal_task WHERE assignee_id="
                "(SELECT id FROM user WHERE username='post-dorm')"
            )
            assigned_before = cur.fetchone()["c"]
            cur.execute(
                "UPDATE user SET status=0 WHERE username='post-dorm' AND account_type='post' AND area_id=3"
            )
            disable_rows = cur.rowcount
            cur.execute("SELECT status FROM user WHERE username='post-dorm'")
            post_after = cur.fetchone()

        rec.note(
            "前置条件",
            f"- 区域 3：`{json.dumps(area_row, ensure_ascii=False, default=str)}`\n"
            f"- post-dorm 停用前：`{json.dumps(post_before, ensure_ascii=False, default=str)}`\n"
            f"- 停用 UPDATE 影响行数：{disable_rows}；停用后 status：`{post_after}`\n"
            f"- 停用前 post-dorm 承接任务数：{assigned_before}\n"
            f"- 目标事件查询（CAM-03 pending）：`{json.dumps(target, ensure_ascii=False, default=str)}`",
        )
        if not rec.check("前置：区域 3 启用且 post-dorm 存在并停用成功",
                         area_row is not None and area_row["enabled"] == 1 and post_before is not None
                         and post_before["status"] == 1 and post_after is not None
                         and post_after["status"] == 0 and disable_rows == 1,
                         f"area={area_row} post_before={post_before} post_after={post_after} rows={disable_rows}"):
            return
        if not rec.check("前置：存在 CAM-03（宿舍区）的 pending 事件",
                         target is not None and target["area_id"] == 3 and target["area_name"] == "宿舍区",
                         f"target={target}"):
            return
        event_id = target["id"]
        post_dorm_id = post_before["id"]

        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, staff_id, real_name FROM user WHERE username='admin' AND account_type='personal'"
            )
            admin_row = cur.fetchone()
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
            "操作人与前置计数",
            f"- admin：`{json.dumps(admin_row, ensure_ascii=False, default=str)}`\n"
            f"- 复核前：disposal_task(事件)={task_before} event_review(事件)={review_before}；"
            f"max id：task={max_task_id} progress={max_progress_id} review={max_review_id} log={max_log_id}",
        )

        # ---- 提交复核 valid ----
        review_req_body = {"result": "valid"}
        review_url = f"{BASE}/events/{event_id}/review"
        resp = client.post(f"/events/{event_id}/review", json=review_req_body, headers=headers)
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
        rec.check("data.status == pending_dispatch", data.get("status") == "pending_dispatch",
                  f"status={data.get('status')}")
        rec.check("data.dispatch.dispatched == false", dispatch.get("dispatched") is False,
                  f"dispatched={dispatch.get('dispatched')}")
        rec.check("data.dispatch.reason == no_post_account",
                  dispatch.get("reason") == "no_post_account", f"reason={dispatch.get('reason')}")

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute("SELECT status FROM event WHERE id=%s", (event_id,))
            ev_after = cur.fetchone()
            cur.execute("SELECT * FROM disposal_task WHERE event_id=%s ORDER BY id", (event_id,))
            tasks_after = cur.fetchall()
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM disposal_task")
            new_max_task_id = cur.fetchone()["m"]
            cur.execute(
                "SELECT COUNT(*) AS c FROM disposal_task WHERE assignee_id=%s AND id>%s",
                (post_dorm_id, max_task_id),
            )
            new_assigned_to_dorm = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task WHERE assignee_id=%s", (post_dorm_id,))
            assigned_after = cur.fetchone()["c"]
            cur.execute("SELECT * FROM task_progress WHERE id>%s ORDER BY id", (max_progress_id,))
            progress_new = cur.fetchall()
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM task_progress")
            new_max_progress_id = cur.fetchone()["m"]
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
            f"- 该事件 disposal_task：`{json.dumps(tasks_after, ensure_ascii=False, default=str)}`\n"
            f"- 新增 task_progress（> {max_progress_id}）：`{json.dumps(progress_new, ensure_ascii=False, default=str)}`\n"
            f"- post-dorm 承接任务数：before={assigned_before} after={assigned_after} new={new_assigned_to_dorm}\n"
            f"- 新增 event_review：`{json.dumps(review_rows, ensure_ascii=False, default=str)}`\n"
            f"- 新增 system_log(event.review)：`{json.dumps(log_rows, ensure_ascii=False, default=str)}`",
        )

        rec.check("库中 event.status == pending_dispatch",
                  ev_after is not None and ev_after["status"] == "pending_dispatch",
                  f"ev_after={ev_after}")
        rec.check("该事件无新增 disposal_task（行数不变且为 0）",
                  len(tasks_after) == task_before, f"before={task_before} after={len(tasks_after)}")
        rec.check("全局 disposal_task 最大 id 不变（未创建任务）",
                  new_max_task_id == max_task_id, f"before={max_task_id} after={new_max_task_id}")
        rec.check("不派给停用账号 post-dorm（其承接任务数不变且无新增）",
                  assigned_after == assigned_before and new_assigned_to_dorm == 0 and assigned_after == 1,
                  f"before={assigned_before} after={assigned_after} new={new_assigned_to_dorm}")
        rec.check("无新增 task_progress 行",
                  len(progress_new) == 0 and new_max_progress_id == max_progress_id,
                  f"progress_new={progress_new} before_max={max_progress_id}")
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
                      and detail_obj.get("toStatus") == "pending_dispatch")
            log_detail = f"log={log_rows[0]} parsed_detail={detail_obj}"
        else:
            log_detail = f"log_rows={log_rows}"
        rec.check("system_log 新增 event.review 且 detail 含 fromStatus=pending → toStatus=pending_dispatch",
                  log_ok, log_detail)

        # ---- 详情接口复核 ----
        detail_resp = client.get(f"/events/{event_id}", headers=headers)
        detail_json = detail_resp.json() if detail_resp.content else {}
        rec.check("GET /events/{id} 返回 status == pending_dispatch",
                  detail_resp.status_code == 200 and _get(detail_json, "data", "status") == "pending_dispatch",
                  f"HTTP {detail_resp.status_code} data.status={_get(detail_json, 'data', 'status')} "
                  f"body={detail_resp.text[:500]}")
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            try:
                with conn.cursor() as cur:
                    cur.execute("UPDATE user SET status=1 WHERE username='post-dorm' AND status=0")
            except Exception:  # noqa: BLE001
                pass
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-04-03 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
