r"""TC-04-06 复核无效：事件转 false_alarm，不生成任务，写复核记录。

断言来源：openspec/specs/event-review/spec.md「复核无效与重复复核冲突 / 复核无效直接误报归档」、
docs/04 §5 复核端点、docs/05 §1.2 T3 / §1.3 复核无效副作用、docs/course/测试用例表.md TC-04-06。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-04-06.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-04-06_{RUN_TS}.md"

TARGET_EVENT_ID = 173
NOTE = "蒸汽误报"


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
            f"# TC-04-06 执行报告 {RUN_TS}",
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


def test_TC_04_06_review_invalid_to_false_alarm():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-04-06.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    event_id = TARGET_EVENT_ID
    event_updated_before = None
    review_max_before = None
    log_max_before = None
    created_review_ids = []
    created_log_ids = []
    review_done = False
    try:
        # ---- 登录 admin ----
        login_body = {"username": "admin", "password": "Admin@123"}
        login_resp = client.post("/auth/login", json=login_body)
        login_json = login_resp.json() if login_resp.content else {}
        token = _get(login_json, "data", "token")
        login_user = _get(login_json, "data", "user", default={}) or {}
        rec.note(
            "登录 admin",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(login_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {login_resp.status_code} code={login_json.get('code')} token={'有' if token else '无'} "
            f"user=`{json.dumps(login_user, ensure_ascii=False)}`",
        )
        if not rec.check("admin 登录 HTTP 200 且 code=0 且有 token",
                         login_resp.status_code == 200 and login_json.get("code") == 0 and bool(token),
                         f"status={login_resp.status_code} body={login_resp.text[:500]}"):
            return
        if not rec.check("登录账号为个人账号 admin（account_type=personal, userId=1）",
                         login_user.get("accountType") == "personal" and login_user.get("id") == 1,
                         f"user={login_user}"):
            return
        headers = {"Authorization": f"Bearer {token}"}

        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)

        # ---- 取目标事件 173 ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT e.id, e.event_no, e.event_type, e.event_level, e.status, e.updated_at, "
                "c.id AS camera_id, c.code AS camera_code, c.area_id "
                "FROM event e JOIN camera c ON c.id = e.camera_id WHERE e.id=%s",
                (TARGET_EVENT_ID,),
            )
            target = cur.fetchone()
            cur.execute(
                "SELECT id, staff_id, real_name FROM user WHERE username='admin' AND account_type='personal'"
            )
            admin_row = cur.fetchone()

        rec.note(
            "目标事件与操作人",
            f"- 目标：事件 id={TARGET_EVENT_ID}\n"
            f"- 结果：`{json.dumps(target, ensure_ascii=False, default=str)}`\n"
            f"- admin：`{json.dumps(admin_row, ensure_ascii=False, default=str)}`",
        )
        if not rec.check("前置：事件 173 存在、为 CAM-02（区域 2）且状态 pending",
                         target is not None
                         and target["status"] == "pending"
                         and target["camera_code"] == "CAM-02"
                         and target["area_id"] == 2,
                         f"target={target}"):
            return
        event_id = target["id"]
        event_updated_before = target.get("updated_at")

        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM event_review WHERE event_id=%s", (event_id,))
            review_before = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task WHERE event_id=%s", (event_id,))
            task_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM disposal_task")
            max_task_id = cur.fetchone()["m"]
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM task_progress")
            max_progress_id = cur.fetchone()["m"]
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM event_review")
            max_review_id = cur.fetchone()["m"]
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM system_log")
            max_log_id = cur.fetchone()["m"]
        review_max_before = max_review_id
        log_max_before = max_log_id

        rec.note(
            "前置计数",
            f"- 事件 {event_id}：event_review={review_before} disposal_task={task_before}\n"
            f"- 全局 max id：task={max_task_id} progress={max_progress_id} "
            f"review={max_review_id} log={max_log_id}",
        )

        # ---- 提交复核 invalid ----
        review_req_body = {"result": "invalid", "note": NOTE}
        review_url = f"{BASE}/events/{event_id}/review"
        resp = client.post(f"/events/{event_id}/review", json=review_req_body, headers=headers)
        resp_json = resp.json() if resp.content else {}
        rec.note(
            "复核请求与响应",
            f"- 请求：`POST {review_url}` headers=`Authorization: Bearer <admin token>` "
            f"body=`{json.dumps(review_req_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp.status_code}\n```json\n{json.dumps(resp_json, ensure_ascii=False, indent=2)}\n```",
        )

        # ---- HTTP 断言 ----
        data = resp_json.get("data") if isinstance(resp_json.get("data"), dict) else {}
        rec.check("HTTP 200", resp.status_code == 200,
                  f"status={resp.status_code} body={resp.text[:800]}")
        rec.check("code == 0", resp_json.get("code") == 0,
                  f"code={resp_json.get('code')} message={resp_json.get('message')}")
        rec.check("data.eventId == 事件 id",
                  data.get("eventId") == event_id, f"eventId={data.get('eventId')}")
        rec.check("data.status == false_alarm",
                  data.get("status") == "false_alarm", f"status={data.get('status')}")
        rec.check("data.dispatch == null",
                  "dispatch" in data and data.get("dispatch") is None,
                  f"dispatch={data.get('dispatch')!r}")

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute("SELECT status FROM event WHERE id=%s", (event_id,))
            ev_after = cur.fetchone()
            cur.execute(
                "SELECT * FROM event_review WHERE event_id=%s AND id>%s ORDER BY id",
                (event_id, max_review_id),
            )
            review_rows = cur.fetchall()
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task WHERE event_id=%s", (event_id,))
            task_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM disposal_task")
            new_max_task_id = cur.fetchone()["m"]
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM task_progress")
            new_max_progress_id = cur.fetchone()["m"]
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM event_review")
            new_max_review_id = cur.fetchone()["m"]
            cur.execute(
                "SELECT * FROM system_log WHERE id>%s AND module='event' AND action='event.review' "
                "AND target_type='event' AND target_id=%s ORDER BY id",
                (max_log_id, str(event_id)),
            )
            log_rows = cur.fetchall()
        created_review_ids = [int(r["id"]) for r in review_rows]
        created_log_ids = [int(r["id"]) for r in log_rows]
        review_done = len(created_review_ids) == 1 and len(created_log_ids) == 1

        rec.note(
            "数据库落库结果",
            f"- event.status：`{json.dumps(ev_after, ensure_ascii=False, default=str)}`\n"
            f"- 事件 {event_id} disposal_task：before={task_before} after={task_after}；"
            f"global max task：before={max_task_id} after={new_max_task_id}\n"
            f"- task_progress max：before={max_progress_id} after={new_max_progress_id}\n"
            f"- 新增 event_review：`{json.dumps(review_rows, ensure_ascii=False, default=str)}`\n"
            f"- 新增 system_log(event.review)：`{json.dumps(log_rows, ensure_ascii=False, default=str)}`",
        )

        rec.check("event.status == false_alarm",
                  ev_after is not None and ev_after["status"] == "false_alarm",
                  f"ev_after={ev_after}")
        rec.check("新增 1 行 event_review",
                  len(review_rows) == 1, f"rows={len(review_rows)}")
        rv = review_rows[0] if len(review_rows) == 1 else {}
        rec.check("event_review.review_type == initial",
                  rv.get("review_type") == "initial", f"review_type={rv.get('review_type')}")
        rec.check("event_review.result == invalid",
                  rv.get("result") == "invalid", f"result={rv.get('result')}")
        rec.check("event_review.note == 蒸汽误报",
                  rv.get("note") == NOTE, f"note={rv.get('note')!r}")
        rec.check("event_review.reviewer_id == 1",
                  rv.get("reviewer_id") == 1, f"reviewer_id={rv.get('reviewer_id')}")
        rec.check("event_review.staff_id == null（admin 未绑定自然人）",
                  rv.get("staff_id") is None, f"staff_id={rv.get('staff_id')}")
        rec.check("该事件未新增 disposal_task 且全局最大 task id 不变",
                  task_after == task_before and new_max_task_id == max_task_id,
                  f"event_tasks={task_before}->{task_after} max_task={max_task_id}->{new_max_task_id}")
        rec.check("未新增 task_progress（全局最大 id 不变）",
                  new_max_progress_id == max_progress_id,
                  f"max_before={max_progress_id} max_after={new_max_progress_id}")

        log = log_rows[0] if len(log_rows) == 1 else {}
        detail_text = log.get("detail") or ""
        if isinstance(detail_text, dict):
            detail_text = json.dumps(detail_text, ensure_ascii=False)
        rec.check("system_log 新增 1 行 module=event / action=event.review",
                  len(log_rows) == 1 and log.get("module") == "event" and log.get("action") == "event.review",
                  f"rows={len(log_rows)} sample={log_rows[:2]}")
        rec.check("system_log.detail 含 fromStatus=pending 与 toStatus=false_alarm",
                  "fromStatus" in str(detail_text) and "pending" in str(detail_text)
                  and "toStatus" in str(detail_text) and "false_alarm" in str(detail_text),
                  f"detail={detail_text}")

        # ---- 详情接口复核 ----
        detail_resp = client.get(f"/events/{event_id}", headers=headers)
        detail_json = detail_resp.json() if detail_resp.content else {}
        detail_data = _get(detail_json, "data", default={}) or {}
        rec.check("GET /events/{id} 返回 status == false_alarm",
                  detail_resp.status_code == 200 and detail_data.get("status") == "false_alarm",
                  f"HTTP {detail_resp.status_code} data.status={detail_data.get('status')} "
                  f"body={detail_resp.text[:500]}")
        reviews = detail_data.get("reviews") if isinstance(detail_data, dict) else None
        rec.check("详情 reviews 含 1 条 invalid 复核记录",
                  isinstance(reviews, list) and len(reviews) == 1
                  and reviews[0].get("result") == "invalid" and reviews[0].get("note") == NOTE,
                  f"reviews={reviews}")
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            try:
                if review_done:
                    with conn.cursor() as cur:
                        cur.execute(
                            "UPDATE event SET status='pending', updated_at=%s WHERE id=%s",
                            (event_updated_before, event_id),
                        )
                        if created_review_ids:
                            cur.execute(
                                "DELETE FROM event_review WHERE id IN (%s)"
                                % ",".join(["%s"] * len(created_review_ids)),
                                created_review_ids,
                            )
                        if created_log_ids:
                            cur.execute(
                                "DELETE FROM system_log WHERE id IN (%s)"
                                % ",".join(["%s"] * len(created_log_ids)),
                                created_log_ids,
                            )
                        cur.execute("SELECT status FROM event WHERE id=%s", (event_id,))
                        ev_restored = cur.fetchone()
                        cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM event_review")
                        rev_max_now = cur.fetchone()["m"]
                        cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM system_log")
                        log_max_now = cur.fetchone()["m"]
                    rec.check(
                        "收尾：恢复事件 173 为 pending 并删除本次复核与日志，event_review/system_log 最大 id 恢复执行前",
                        ev_restored is not None and ev_restored["status"] == "pending"
                        and int(rev_max_now) == int(review_max_before)
                        and int(log_max_now) == int(log_max_before),
                        f"event={ev_restored} review_max={review_max_before}->{rev_max_now} log_max={log_max_before}->{log_max_now}",
                    )
            except Exception:
                pass
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-04-06 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
