r"""TC-06-06 取消后重新指派（API + WS 超时扫描）：取消 pending_accept 任务后重新指派同一事件。

动态选 pending_accept 任务 T0（无则用 admin 指派 pending_dispatch 事件生成），admin 取消：
- 响应 HTTP 200 / code=0 / data 恰好 6 键（taskId/taskNo/status/eventId/eventStatus/reason）
- 事件回 pending_dispatch，取消写 task_progress(cancel) 与 system_log(task.cancel)
随后 admin 重新指派同一事件给 A：
- 响应 taskId=T1 != T0 / taskNo 正则且不同于 T0 / eventStatus=pending_accept / deadline 带时区
- 详情：T0 cancelled/已取消/overdue=false/末条进度 cancel；列表 status=cancelled 含 T0；T1 与事件 pending_accept
- DB：T1 新增 1 行、task_progress(cancel+create) 与 system_log(task.cancel+task.assign) 各 +2、event_review/feedback 不变
超时扫描：admin WS 连接，将 T0.deadline 改为过去 5 分钟，等扫描间隔+2 秒不收到 T0 的 task.timeout，
T0 overdue=false，system_log 不变。

断言来源：openspec/specs/task-cancel/spec.md「取消状态转移与事件联动」「取消后查询、重新指派与推送 /
已取消任务不参与超时扫描」、docs/04 §6、tests/CASES.md TC-06-06。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-06-06.py -q
"""

from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx
import pymysql

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://127.0.0.1:8000/api/v1"
REPORT_DIR = ROOT / "tests" / "reports"
RUN_TS = datetime.now().strftime("%Y%m%d_%H%M%S")
REPORT_PATH = REPORT_DIR / f"run_TC-06-06_{RUN_TS}.md"
REASON = "重复派发，现场已核实无需处置"
TASK_NO_RE = re.compile(r"^TK-\d{8}-\d{4}$")

NODE_WS_SCRIPT = r"""
const token = process.argv[1];
const ws = new WebSocket('ws://127.0.0.1:8000/ws?token=' + encodeURIComponent(token));
function out(line) { process.stdout.write(line + '\n'); }
ws.addEventListener('open', () => out('READY'));
ws.addEventListener('message', (e) => out('MSG ' + String(e.data)));
ws.addEventListener('close', (e) => { out('CLOSED ' + e.code); process.exit(0); });
ws.addEventListener('error', () => out('ERROR'));
let stopped = false;
process.stdin.on('data', (d) => {
  if (String(d).includes('stop') && !stopped) {
    stopped = true;
    try { ws.close(); } catch (err) {}
    setTimeout(() => process.exit(0), 300);
  }
});
setTimeout(() => { try { ws.close(); } catch (err) {} setTimeout(() => process.exit(0), 300); }, 20000);
"""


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


def _scan_seconds():
    env_file = ROOT / "server" / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if s.startswith("WS_TIMEOUT_SCAN_SEC="):
                try:
                    v = float(s.split("=", 1)[1].strip())
                    if v > 0:
                        return v
                except Exception:
                    break
    return 5.0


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
            f"# TC-06-06 执行报告（API + WS） {RUN_TS}",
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


def _log_detail(raw):
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8", errors="replace")
    if isinstance(raw, str):
        try:
            return json.loads(raw) or {}
        except Exception:
            return {}
    return raw or {}


class WsClient:
    def __init__(self, token):
        self.proc = subprocess.Popen(
            ["node", "-e", NODE_WS_SCRIPT, token],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        self.lines = []
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self._reader, daemon=True)
        self.thread.start()

    def _reader(self):
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            with self.lock:
                self.lines.append(line.rstrip("\r\n"))

    def snapshot(self):
        with self.lock:
            return list(self.lines)

    def wait_for(self, predicate, timeout=6.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for line in self.snapshot():
                if predicate(line):
                    return line
            time.sleep(0.05)
        return None

    def stop(self):
        try:
            if self.proc.stdin:
                self.proc.stdin.write("stop\n")
                self.proc.stdin.flush()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=3)
        except Exception:
            self.proc.kill()
        self.thread.join(timeout=1)


def test_TC_06_06_cancel_and_reassign():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-06-06.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    ws = None
    deadline_original = None
    deadline_changed = False
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)

        # ---- 登录 admin / post-gate ----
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

        # ---- 选 T0：复用现成 pending_accept 任务，否则 admin 指派生成 ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT t.id AS task_id, t.task_no, t.event_id, t.assignee_id, e.event_no, e.status AS event_status, "
                "u.real_name, u.area_id AS user_area_id, c.area_id AS camera_area_id "
                "FROM disposal_task t JOIN event e ON e.id=t.event_id JOIN user u ON u.id=t.assignee_id "
                "JOIN camera c ON c.id=e.camera_id "
                "WHERE t.status='pending_accept' AND e.status='pending_accept' "
                "AND u.account_type='post' AND u.status=1 AND u.deleted_at IS NULL AND u.area_id=c.area_id "
                "ORDER BY t.id LIMIT 1"
            )
            reuse = cur.fetchone()
        create_mode = False
        if reuse is not None and int(reuse["assignee_id"]) == 7:
            t0_id = int(reuse["task_id"])
            event_id = int(reuse["event_id"])
            a_id = int(reuse["assignee_id"])
            a_name = reuse["real_name"]
            event_no = reuse["event_no"]
            rec.note("前置：复用已有 pending_accept 任务", f"- `{json.dumps(reuse, ensure_ascii=False, default=str)}`")
        else:
            # 造数：取无未完成任务的 pending_dispatch 事件（优先事件 176，camera area 6）
            with conn.cursor() as cur:
                unfinished = "('pending_accept','processing','pending_recheck')"
                cur.execute(
                    "SELECT e.id, e.event_no, e.status, e.camera_id, c.area_id FROM event e "
                    "JOIN camera c ON c.id=e.camera_id WHERE e.id=176 AND e.status='pending_dispatch' "
                    f"AND c.area_id=6 AND NOT EXISTS (SELECT 1 FROM disposal_task t WHERE t.event_id=e.id AND t.status IN {unfinished})"
                )
                ev = cur.fetchone()
                if ev is None:
                    cur.execute(
                        "SELECT e.id, e.event_no, e.status, e.camera_id, c.area_id FROM event e "
                        "JOIN camera c ON c.id=e.camera_id WHERE e.status='pending_dispatch' AND c.area_id=6 "
                        f"AND NOT EXISTS (SELECT 1 FROM disposal_task t WHERE t.event_id=e.id AND t.status IN {unfinished}) "
                        "ORDER BY e.id LIMIT 1"
                    )
                    ev = cur.fetchone()
            if ev is None:
                rec.check("前置：存在可指派的 pending_dispatch 事件（camera area 6）", False, "无候选事件")
                return
            event_id = int(ev["id"])
            event_no = ev["event_no"]
            a_id = 7
            a_name = user_pg.get("realName") or "校门保安亭"
            create_mode = True
            resp_create = client.post("/tasks", json={"eventId": event_id, "assigneeId": a_id}, headers=headers_ad)
            body_create = resp_create.json() if resp_create.content else {}
            rec.note(
                "前置：单独运行无 pending_accept 任务，admin 指派生成 T0",
                f"- 事件 {event_id}（{event_no}）→ post-gate(7)\n"
                f"- 响应：HTTP {resp_create.status_code} `{json.dumps(body_create, ensure_ascii=False)}`",
            )
            if not rec.check(
                "前置：admin 指派 pending_dispatch 事件生成 T0 成功（HTTP 200 / code == 0 / taskId 正整数 / eventStatus == pending_accept）",
                resp_create.status_code == 200
                and body_create.get("code") == 0
                and isinstance(_get(body_create, "data", "taskId"), int)
                and _get(body_create, "data", "eventStatus") == "pending_accept",
                f"status={resp_create.status_code} body={resp_create.text[:400]}",
            ):
                return
            t0_id = int(_get(body_create, "data", "taskId"))

        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, task_no, event_id, assignee_id, status, accepted_at, started_at, submitted_at, finished_at, deadline "
                "FROM disposal_task WHERE id=%s",
                (t0_id,),
            )
            t0_before = cur.fetchone()
            cur.execute("SELECT id, event_no, status FROM event WHERE id=%s", (event_id,))
            event_before = cur.fetchone()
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
            cur.execute("SELECT COUNT(*) AS c FROM disposal_feedback")
            feedback_count_before = int(cur.fetchone()["c"])
        rec.note(
            "取消前基准（T0 / 事件 E / 全局）",
            f"- T0：`{json.dumps(t0_before, ensure_ascii=False, default=str)}`\n"
            f"- 事件 E：`{json.dumps(event_before, ensure_ascii=False, default=str)}`\n"
            f"- 全局：disposal_task={task_count_before}/{task_max_before} task_progress={progress_count_before}/{progress_max_before} "
            f"system_log={log_count_before}/{log_max_before} event_review={review_count_before}/{review_max_before} "
            f"disposal_feedback={feedback_count_before}",
        )
        if not rec.check(
            f"前置：T0（{t0_before['task_no'] if t0_before else None}）与事件 {event_id}（{event_no}）均为 pending_accept，且 T0 承接账号为启用岗位账号（id={a_id} / {a_name}）",
            t0_before is not None
            and t0_before["status"] == "pending_accept"
            and t0_before["event_id"] == event_id
            and int(t0_before["assignee_id"]) == a_id
            and event_before is not None
            and event_before["status"] == "pending_accept",
            f"t0={t0_before} event={event_before}",
        ):
            return
        t0_task_no = t0_before["task_no"]
        rec.note("选取方式", "- " + ("admin 指派新建 T0（单独运行）" if create_mode else "复用前序用例留下的 pending_accept 任务 T0（run_all）"))

        # ---- ① 取消任务 ----
        resp_cancel = client.post(f"/tasks/{t0_id}/cancel", json={"reason": REASON}, headers=headers_ad)
        body_cancel = resp_cancel.json() if resp_cancel.content else {}
        data_cancel = body_cancel.get("data") or {}
        rec.note(
            "取消任务请求与响应",
            f"- 请求：`POST {BASE}/tasks/{t0_id}/cancel` body=`{json.dumps({'reason': REASON}, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp_cancel.status_code}\n```json\n{json.dumps(body_cancel, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "取消：HTTP 200 / code == 0 / message == ok",
            resp_cancel.status_code == 200 and body_cancel.get("code") == 0 and body_cancel.get("message") == "ok",
            f"status={resp_cancel.status_code} body={resp_cancel.text[:400]}",
        )
        rec.check(
            "取消：data 恰好 6 键 taskId/taskNo/status/eventId/eventStatus/reason 且值正确",
            isinstance(body_cancel.get("data"), dict)
            and set(data_cancel.keys()) == {"taskId", "taskNo", "status", "eventId", "eventStatus", "reason"}
            and data_cancel.get("taskId") == t0_id
            and data_cancel.get("taskNo") == t0_task_no
            and data_cancel.get("status") == "cancelled"
            and data_cancel.get("eventId") == event_id
            and data_cancel.get("eventStatus") == "pending_dispatch"
            and data_cancel.get("reason") == REASON,
            f"data={data_cancel}",
        )

        # ---- ② 重新指派同一事件 ----
        resp_reassign = client.post("/tasks", json={"eventId": event_id, "assigneeId": a_id}, headers=headers_ad)
        body_reassign = resp_reassign.json() if resp_reassign.content else {}
        data_reassign = body_reassign.get("data") or {}
        t1_id = data_reassign.get("taskId")
        rec.note(
            "重新指派请求与响应",
            f"- 请求：`POST {BASE}/tasks` body=`{json.dumps({'eventId': event_id, 'assigneeId': a_id}, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp_reassign.status_code}\n```json\n{json.dumps(body_reassign, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "重新指派：HTTP 200 / code == 0 / message == ok",
            resp_reassign.status_code == 200 and body_reassign.get("code") == 0 and body_reassign.get("message") == "ok",
            f"status={resp_reassign.status_code} body={resp_reassign.text[:400]}",
        )
        deadline_resp = _parse_iso(data_reassign.get("deadline"))
        rec.check(
            "重新指派：taskId=T1 正整数且 != T0 / taskNo 匹配 ^TK-\\d{8}-\\d{4}$ 且 != T0.task_no / eventId=E / eventStatus=pending_accept / assigneeId=A.id / assigneeName=A.real_name / deadline 带 +08:00",
            isinstance(t1_id, int)
            and not isinstance(t1_id, bool)
            and t1_id > 0
            and t1_id != t0_id
            and isinstance(data_reassign.get("taskNo"), str)
            and bool(TASK_NO_RE.match(data_reassign.get("taskNo") or ""))
            and data_reassign.get("taskNo") != t0_task_no
            and data_reassign.get("eventId") == event_id
            and data_reassign.get("eventStatus") == "pending_accept"
            and data_reassign.get("assigneeId") == a_id
            and data_reassign.get("assigneeName") == a_name
            and isinstance(data_reassign.get("deadline"), str)
            and "+08:00" in str(data_reassign.get("deadline"))
            and deadline_resp is not None
            and deadline_resp.tzinfo is not None,
            f"data={data_reassign}",
        )
        if not isinstance(t1_id, int) or isinstance(t1_id, bool) or t1_id <= 0:
            return

        # ---- ③ 详情与列表 ----
        d0_resp = client.get(f"/tasks/{t0_id}", headers=headers_ad)
        d0_json = d0_resp.json() if d0_resp.content else {}
        d0 = d0_json.get("data") or {}
        p0 = d0.get("progress") or []
        last_p0 = p0[-1] if p0 else {}
        rec.note(
            "取消后任务 T0 详情",
            f"- GET /tasks/{t0_id} HTTP {d0_resp.status_code}\n```json\n{json.dumps(d0_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "详情 T0：HTTP 200 / code == 0 / status == cancelled / statusLabel == 已取消 / overdue == false",
            d0_resp.status_code == 200
            and d0_json.get("code") == 0
            and d0.get("status") == "cancelled"
            and d0.get("statusLabel") == "已取消"
            and d0.get("overdue") is False,
            f"status={d0_resp.status_code} d0={ {k: d0.get(k) for k in ('status', 'statusLabel', 'overdue')} }",
        )
        rec.check(
            "详情 T0：progress 末条 action=cancel / actionLabel=取消任务 / fromStatus=pending_accept / toStatus=cancelled / content=REASON / operatorId=1 / staffId=null",
            last_p0.get("action") == "cancel"
            and last_p0.get("actionLabel") == "取消任务"
            and last_p0.get("fromStatus") == "pending_accept"
            and last_p0.get("toStatus") == "cancelled"
            and last_p0.get("content") == REASON
            and last_p0.get("operatorId") == 1
            and last_p0.get("staffId") is None,
            f"last_progress={last_p0}",
        )

        list_resp = client.get("/tasks", params={"status": "cancelled", "size": 100}, headers=headers_ad)
        list_json = list_resp.json() if list_resp.content else {}
        items = _get(list_json, "data", "items", default=[]) or []
        matched = [it for it in items if isinstance(it, dict) and it.get("id") == t0_id]
        rec.note(
            "任务列表 status=cancelled",
            f"- GET /tasks?status=cancelled size=100：HTTP {list_resp.status_code} total={_get(list_json, 'data', 'total')} "
            f"命中 T0={len(matched)} 条：{json.dumps(matched[:1], ensure_ascii=False)}",
        )
        rec.check(
            "列表：GET /tasks?status=cancelled 返回 200 / code == 0，items 含 T0 且 statusLabel == 已取消",
            list_resp.status_code == 200
            and list_json.get("code") == 0
            and len(matched) == 1
            and matched[0].get("statusLabel") == "已取消",
            f"status={list_resp.status_code} matched={matched}",
        )

        d1_resp = client.get(f"/tasks/{t1_id}", headers=headers_ad)
        d1_json = d1_resp.json() if d1_resp.content else {}
        d1 = d1_json.get("data") or {}
        rec.note(
            "重新指派后任务 T1 详情",
            f"- GET /tasks/{t1_id}：HTTP {d1_resp.status_code} status={d1.get('status')} eventEventStatus={_get(d1, 'event', 'eventStatus')}",
        )
        rec.check(
            "详情 T1：GET /tasks/{T1} data.status == pending_accept / data.event.eventStatus == pending_accept",
            d1_resp.status_code == 200
            and d1_json.get("code") == 0
            and d1.get("status") == "pending_accept"
            and _get(d1, "event", "eventStatus") == "pending_accept",
            f"status={d1_resp.status_code} d1={ {k: d1.get(k) for k in ('status', 'event')} }",
        )

        ev_resp = client.get(f"/events/{event_id}", headers=headers_ad)
        ev_json = ev_resp.json() if ev_resp.content else {}
        ev_data = ev_json.get("data") or {}
        rec.note("事件详情", f"- GET /events/{event_id}：HTTP {ev_resp.status_code} status={ev_data.get('status')}")
        rec.check(
            f"GET /events/{event_id}：data.status == pending_accept",
            ev_resp.status_code == 200 and ev_json.get("code") == 0 and ev_data.get("status") == "pending_accept",
            f"status={ev_resp.status_code} data={ev_data.get('status')}",
        )

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, task_no, event_id, status, accepted_at, started_at, submitted_at, finished_at FROM disposal_task WHERE id=%s",
                (t0_id,),
            )
            t0_after = cur.fetchone()
            cur.execute("SELECT id, task_no, event_id, status, assignee_id FROM disposal_task WHERE id=%s", (t1_id,))
            t1_after = cur.fetchone()
            cur.execute("SELECT id, status FROM event WHERE id=%s", (event_id,))
            event_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM disposal_task")
            task_after = cur.fetchone()
            cur.execute(
                "SELECT id, task_id, action, operator_id, staff_id, from_status, to_status, content FROM task_progress "
                "WHERE id > %s ORDER BY id",
                (progress_max_before,),
            )
            new_progress = cur.fetchall()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM task_progress")
            progress_after = cur.fetchone()
            cur.execute(
                "SELECT id, user_id, module, action, target_type, target_id, detail, success FROM system_log "
                "WHERE id > %s ORDER BY id",
                (log_max_before,),
            )
            new_logs = cur.fetchall()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
            log_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM event_review")
            review_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM disposal_feedback")
            feedback_after = int(cur.fetchone()["c"])

        cancel_progress = [r for r in new_progress if r.get("task_id") == t0_id and r.get("action") == "cancel"]
        create_progress = [r for r in new_progress if r.get("task_id") == t1_id and r.get("action") == "create"]
        cancel_logs = [r for r in new_logs if r.get("action") == "task.cancel"]
        assign_logs = [r for r in new_logs if r.get("action") == "task.assign"]
        cancel_detail = _log_detail(cancel_logs[0].get("detail")) if cancel_logs else {}
        rec.note(
            "取消与重新指派后的数据库结果",
            f"- T0：`{json.dumps(t0_after, ensure_ascii=False, default=str)}`\n"
            f"- T1：`{json.dumps(t1_after, ensure_ascii=False, default=str)}`\n"
            f"- 事件 {event_id}：`{json.dumps(event_after, ensure_ascii=False, default=str)}`\n"
            f"- 新增 task_progress：`{json.dumps(new_progress, ensure_ascii=False, default=str)}`\n"
            f"- 新增 system_log：`{json.dumps(new_logs, ensure_ascii=False, default=str)}`\n"
            f"- 全局：disposal_task {task_count_before}/{task_max_before} → {task_after}；"
            f"task_progress {progress_count_before}/{progress_max_before} → {progress_after}；"
            f"system_log {log_count_before}/{log_max_before} → {log_after}；"
            f"event_review {review_count_before}/{review_max_before} → {review_after}；"
            f"disposal_feedback {feedback_count_before} → {feedback_after}",
        )
        rec.check(
            "库：T0 status == cancelled / finished_at 与 accepted_at 保持取消前值",
            t0_after is not None
            and t0_after["status"] == "cancelled"
            and t0_after["finished_at"] == t0_before["finished_at"]
            and t0_after["accepted_at"] == t0_before["accepted_at"],
            f"before={t0_before} after={t0_after}",
        )
        rec.check(
            "库：取消新增 1 条 task_progress（task_id=T0 / action=cancel / from_status=pending_accept / to_status=cancelled / content=REASON / operator_id=1 / staff_id=NULL）",
            len(cancel_progress) == 1
            and cancel_progress[0]["from_status"] == "pending_accept"
            and cancel_progress[0]["to_status"] == "cancelled"
            and cancel_progress[0]["content"] == REASON
            and int(cancel_progress[0]["operator_id"]) == 1
            and cancel_progress[0]["staff_id"] is None,
            f"cancel_progress={cancel_progress}",
        )
        rec.check(
            "库：取消新增 1 条 system_log（module=task / action=task.cancel / target_type=task / target_id=str(T0) / success=1，detail 含 fromStatus/toStatus/eventFromStatus/eventToStatus/reason/taskNo/eventId）",
            len(cancel_logs) == 1
            and cancel_logs[0]["module"] == "task"
            and cancel_logs[0]["target_type"] == "task"
            and cancel_logs[0]["target_id"] == str(t0_id)
            and int(cancel_logs[0]["success"]) == 1
            and cancel_detail.get("fromStatus") == "pending_accept"
            and cancel_detail.get("toStatus") == "cancelled"
            and cancel_detail.get("eventFromStatus") == "pending_accept"
            and cancel_detail.get("eventToStatus") == "pending_dispatch"
            and cancel_detail.get("reason") == REASON
            and cancel_detail.get("taskNo") == t0_task_no
            and cancel_detail.get("eventId") == event_id,
            f"cancel_logs={cancel_logs} detail={cancel_detail}",
        )
        rec.check(
            "库：T1 status == pending_accept / event_id == E；事件 E status == pending_accept",
            t1_after is not None
            and t1_after["status"] == "pending_accept"
            and t1_after["event_id"] == event_id
            and event_after is not None
            and event_after["status"] == "pending_accept",
            f"t1={t1_after} event={event_after}",
        )
        rec.check(
            "库：重新指派新增 disposal_task 恰 1 行（全局 +1 且最大 id == T1）",
            int(task_after["c"]) == task_count_before + 1
            and int(task_after["m"]) == t1_id
            and int(task_after["m"]) > task_max_before,
            f"before={task_count_before}/{task_max_before} after={task_after} t1={t1_id}",
        )
        rec.check(
            "库：新增 task_progress 恰 2 条（cancel + create），create 行 task_id=T1 / from_status NULL / to_status=pending_accept / operator_id=1 / staff_id=NULL",
            len(new_progress) == 2
            and len(create_progress) == 1
            and create_progress[0]["from_status"] is None
            and create_progress[0]["to_status"] == "pending_accept"
            and int(create_progress[0]["operator_id"]) == 1
            and create_progress[0]["staff_id"] is None
            and int(progress_after["c"]) == progress_count_before + 2
            and int(progress_after["m"]) > progress_max_before,
            f"new_progress={new_progress} after={progress_after}",
        )
        rec.check(
            "库：新增 system_log 恰 2 条（task.cancel + task.assign），task.assign 行 module=task / target_type=task / target_id=str(T1) / success=1",
            len(new_logs) == 2
            and len(assign_logs) == 1
            and assign_logs[0]["module"] == "task"
            and assign_logs[0]["target_type"] == "task"
            and assign_logs[0]["target_id"] == str(t1_id)
            and int(assign_logs[0]["success"]) == 1
            and int(log_after["c"]) == log_count_before + 2
            and int(log_after["m"]) > log_max_before,
            f"new_logs={new_logs} after={log_after}",
        )
        rec.check(
            "库：event_review 总数与最大 id 不变；disposal_feedback 总数不变",
            int(review_after["c"]) == review_count_before
            and int(review_after["m"]) == review_max_before
            and feedback_after == feedback_count_before,
            f"review={review_after} feedback={feedback_after}",
        )

        # ---- 超时扫描断言 ----
        ws = WsClient(token_ad)
        ready = ws.wait_for(lambda line: line == "READY", timeout=6.0)
        rec.check("WS：admin 连接 /ws 就绪（收到 READY）", ready is not None, f"lines={ws.snapshot()[:5]}")
        scan_sec = _scan_seconds()
        wait_sec = scan_sec + 2.0
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
            r = cur.fetchone()
            scan_log_count_before, scan_log_max_before = int(r["c"]), int(r["m"])
            cur.execute("SELECT deadline FROM disposal_task WHERE id=%s", (t0_id,))
            deadline_original = cur.fetchone()["deadline"]
            cur.execute("UPDATE disposal_task SET deadline = DATE_SUB(NOW(), INTERVAL 5 MINUTE) WHERE id=%s", (t0_id,))
            deadline_changed = True
        rec.note(
            "超时扫描前置",
            f"- 扫描间隔 WS_TIMEOUT_SCAN_SEC={scan_sec}，等待 {wait_sec:.1f} 秒\n"
            f"- T0 deadline：{deadline_original} → 已改为 NOW()-5 分钟\n"
            f"- 等待前 system_log={scan_log_count_before}/{scan_log_max_before}",
        )
        time.sleep(wait_sec)
        lines = ws.snapshot()
        t0_timeouts = []
        for line in lines:
            if not line.startswith("MSG "):
                continue
            try:
                env = json.loads(line[4:])
            except Exception:
                continue
            if env.get("type") == "task.timeout" and _get(env, "data", "taskId") == t0_id:
                t0_timeouts.append(env)
        rec.note(
            "WS 消息快照",
            f"- 全部消息：`{json.dumps(lines, ensure_ascii=False)}`\n- 命中 T0 的 task.timeout 数量：{len(t0_timeouts)}",
        )
        rec.check(
            f"超时扫描：等待 {wait_sec:.1f} 秒未收到 type == task.timeout 且 data.taskId == T0 的消息",
            len(t0_timeouts) == 0,
            f"t0_timeouts={t0_timeouts[:2]}",
        )
        ov_resp = client.get(f"/tasks/{t0_id}", headers=headers_ad)
        ov_json = ov_resp.json() if ov_resp.content else {}
        ov_data = ov_json.get("data") or {}
        rec.check(
            f"超时扫描：GET /tasks/{t0_id} 的 data.overdue == false",
            ov_resp.status_code == 200 and ov_json.get("code") == 0 and ov_data.get("overdue") is False,
            f"status={ov_resp.status_code} overdue={ov_data.get('overdue')}",
        )
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
            scan_log_after = cur.fetchone()
        rec.check(
            "超时扫描：等待期间 system_log 总数与最大 id 不变",
            int(scan_log_after["c"]) == scan_log_count_before and int(scan_log_after["m"]) == scan_log_max_before,
            f"before={scan_log_count_before}/{scan_log_max_before} after={scan_log_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if ws is not None:
            ws.stop()
        if conn is not None and deadline_changed and deadline_original is not None:
            try:
                with conn.cursor() as cur:
                    cur.execute("UPDATE disposal_task SET deadline=%s WHERE id=%s", (deadline_original, t0_id))
            except Exception:
                pass
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-06-06 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
