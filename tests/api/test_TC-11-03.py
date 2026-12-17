r"""TC-11-03 非承接账号接单：返回 40301，状态不变。

对一条承接账号为岗位账号 P 的 pending_accept 任务，使用非承接账号 admin
（personal，有 task:handle 但非 assignee）、他区岗位账号 Q 请求接单，均应 403/40301；
不带 token 请求返回 401/40101；任务与事件保持 pending_accept，不产生进度或日志。

前置：优先复用库中已存在的 pending_accept 任务（run_all 顺序执行时 TC-04-01 为
区域 2 post-lab 建立的待接收任务）；基线无此类任务时，由 admin 复核 valid 自动派发
一条 pending 事件建立。

断言来源：openspec/specs/task-dispatch/spec.md「接单 / 非承接账号不能接单」「接单 /
未登录与无权限」Scenario、docs/04 §6、docs/05 §2、tests/CASES.md TC-11-03。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-11-03.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-11-03_{RUN_TS}.md"

FORBIDDEN_MSG = "无该操作权限"
UNAUTHORIZED_MSG = "未登录或登录已失效"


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
            f"# TC-11-03 执行报告 {RUN_TS}",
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


def test_TC_11_03_non_assignee_accept():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-11-03.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)

        # ---- 登录 admin ----
        resp_ad = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        body_ad = resp_ad.json() if resp_ad.content else {}
        token_ad = _get(body_ad, "data", "token")
        user_ad = _get(body_ad, "data", "user", default={}) or {}
        headers_ad = {"Authorization": f"Bearer {token_ad}"}
        rec.note(
            "登录 admin",
            f"- 响应：HTTP {resp_ad.status_code} code={body_ad.get('code')} "
            f"user=`{json.dumps(user_ad, ensure_ascii=False)}`",
        )
        if not rec.check(
            "admin 登录 HTTP 200 / code == 0 / token 非空（personal、含 task:handle、非任何任务承接账号）",
            resp_ad.status_code == 200
            and body_ad.get("code") == 0
            and isinstance(token_ad, str)
            and bool(token_ad),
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
            "前置：存在 pending_accept 任务且事件 pending_accept、承接账号为岗位账号 P",
            task is not None
            and task["status"] == "pending_accept"
            and task["event_status"] == "pending_accept"
            and task["account_type"] == "post",
            f"task={task}",
        ):
            return
        task_id = int(task["id"])
        event_id = int(task["event_id"])
        assignee_user_id = int(task["assignee_id"])
        assignee_username = task["username"]

        # ---- 他区岗位账号 Q ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, username, account_type, area_id, status FROM user "
                "WHERE account_type='post' AND status=1 AND deleted_at IS NULL AND id<>%s "
                "ORDER BY id LIMIT 1",
                (assignee_user_id,),
            )
            other_post = cur.fetchone()
        rec.note(
            "非承接账号：他区岗位账号 Q",
            f"- 承接账号 P：id={assignee_user_id} username={assignee_username} area={task['user_area_id']}\n"
            f"- 他区岗位账号 Q：`{json.dumps(other_post, ensure_ascii=False, default=str)}`",
        )
        if not rec.check(
            "前置：存在与承接账号不同的其他岗位账号 Q（area 不同）",
            other_post is not None
            and int(other_post["id"]) != assignee_user_id
            and other_post["area_id"] != task["user_area_id"],
            f"other_post={other_post}",
        ):
            return
        resp_q = client.post(
            "/auth/login",
            json={"username": other_post["username"], "password": "Post@123"},
        )
        body_q = resp_q.json() if resp_q.content else {}
        token_q = _get(body_q, "data", "token")
        headers_q = {"Authorization": f"Bearer {token_q}"}
        rec.check(
            f"他区岗位账号 Q（{other_post['username']}）登录 HTTP 200 / code == 0 / token 非空",
            resp_q.status_code == 200 and body_q.get("code") == 0 and isinstance(token_q, str) and bool(token_q),
            f"status={resp_q.status_code} body={resp_q.text[:500]}",
        )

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

        # ---- 非承接账号接单 ----
        def attempt(label, headers, body):
            resp = client.post(f"/tasks/{task_id}/accept", json=body, headers=headers)
            rj = resp.json() if resp.content else {}
            rec.note(
                f"接单请求：{label}",
                f"- 请求：`POST {BASE}/tasks/{task_id}/accept` body=`{json.dumps(body, ensure_ascii=False)}`\n"
                f"- 响应：HTTP {resp.status_code}\n```json\n{json.dumps(rj, ensure_ascii=False, indent=2)}\n```",
            )
            after = _counts(conn)
            return resp, rj, after

        # ① admin（personal，非承接账号）
        resp1, rj1, after1 = attempt("admin（{}）", headers_ad, {})
        rec.check("① admin 接单 HTTP 403", resp1.status_code == 403, f"status={resp1.status_code} body={resp1.text[:500]}")
        rec.check("① admin 接单 code == 40301", rj1.get("code") == 40301, f"code={rj1.get('code')} message={rj1.get('message')}")
        rec.check("① admin 接单 message == 无该操作权限", rj1.get("message") == FORBIDDEN_MSG, f"message={rj1.get('message')!r}")
        rec.check("① admin 接单 data == null", "data" in rj1 and rj1.get("data") is None, f"data={rj1.get('data')!r}")
        rec.check(
            "① admin 接单后 task_progress 总数与最大 id 不变",
            after1["task_progress"] == before_counts["task_progress"],
            f"before={before_counts['task_progress']} after={after1['task_progress']}",
        )
        rec.check(
            "① admin 接单后 system_log 总数与最大 id 不变",
            after1["system_log"] == before_counts["system_log"],
            f"before={before_counts['system_log']} after={after1['system_log']}",
        )

        # ② admin 带 staffId
        resp2, rj2, after2 = attempt("admin（{\"staffId\":1}）", headers_ad, {"staffId": 1})
        rec.check(
            "② admin 带 staffId 接单 HTTP 403 / code == 40301 / message == 无该操作权限 / data == null",
            resp2.status_code == 403
            and rj2.get("code") == 40301
            and rj2.get("message") == FORBIDDEN_MSG
            and "data" in rj2
            and rj2.get("data") is None,
            f"status={resp2.status_code} body={resp2.text[:500]}",
        )
        rec.check(
            "② admin 带 staffId 接单后 task_progress 与 system_log 总数及最大 id 不变",
            after2["task_progress"] == before_counts["task_progress"]
            and after2["system_log"] == before_counts["system_log"],
            f"progress={after2['task_progress']} log={after2['system_log']}",
        )

        # ③ 他区岗位账号 Q
        resp3, rj3, after3 = attempt(f"他区岗位账号 Q（{other_post['username']}）", headers_q, {})
        rec.check("③ 他区岗位账号 Q 接单 HTTP 403", resp3.status_code == 403, f"status={resp3.status_code} body={resp3.text[:500]}")
        rec.check("③ 他区岗位账号 Q 接单 code == 40301", rj3.get("code") == 40301, f"code={rj3.get('code')} message={rj3.get('message')}")
        rec.check("③ 他区岗位账号 Q 接单 message == 无该操作权限", rj3.get("message") == FORBIDDEN_MSG, f"message={rj3.get('message')!r}")
        rec.check("③ 他区岗位账号 Q 接单 data == null", "data" in rj3 and rj3.get("data") is None, f"data={rj3.get('data')!r}")
        rec.check(
            "③ 他区岗位账号 Q 接单后 task_progress 与 system_log 总数及最大 id 不变",
            after3["task_progress"] == before_counts["task_progress"]
            and after3["system_log"] == before_counts["system_log"],
            f"progress={after3['task_progress']} log={after3['system_log']}",
        )

        # ④ 不带 token
        resp4, rj4, after4 = attempt("不带 Authorization 头", {}, {})
        rec.check("④ 不带 token 接单 HTTP 401", resp4.status_code == 401, f"status={resp4.status_code} body={resp4.text[:500]}")
        rec.check("④ 不带 token 接单 code == 40101", rj4.get("code") == 40101, f"code={rj4.get('code')} message={rj4.get('message')}")
        rec.check("④ 不带 token 接单 message == 未登录或登录已失效", rj4.get("message") == UNAUTHORIZED_MSG, f"message={rj4.get('message')!r}")
        rec.check("④ 不带 token 接单 data == null", "data" in rj4 and rj4.get("data") is None, f"data={rj4.get('data')!r}")
        rec.check(
            "④ 不带 token 接单后 task_progress 与 system_log 总数及最大 id 不变",
            after4["task_progress"] == before_counts["task_progress"]
            and after4["system_log"] == before_counts["system_log"],
            f"progress={after4['task_progress']} log={after4['system_log']}",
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
        detail_resp = client.get(f"/tasks/{task_id}", headers=headers_ad)
        detail_json = detail_resp.json() if detail_resp.content else {}
        data = detail_json.get("data") or {}
        progress = data.get("progress") or []
        rec.note(
            "任务详情响应",
            f"- 请求：`GET {BASE}/tasks/{task_id}`（admin token）\n"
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
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-11-03 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
