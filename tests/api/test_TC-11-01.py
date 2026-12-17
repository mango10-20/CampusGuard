r"""TC-11-01 接单（API + WebSocket 部分）：post-gate 对本区域 pending_accept 任务

以 staffId=6（周涛）提交 POST /api/v1/tasks/{id}/accept，校验任务转 processing、
handler_staff_id 落库、事件同步、task_progress(accept) 与 system_log(task.accept) 写入，
以及 event.updated 推送与任务详情进度。

前置：单独运行时事件 176 为 pending_dispatch，先由 admin 人工指派给 post-gate 建立
pending_accept 任务；run_all 顺序执行时 TC-06-01 已建立该任务，直接复用。

断言来源：openspec/specs/task-dispatch/spec.md「接单」Requirement 与「岗位账号正确接单」
Scenario、openspec/specs/realtime-push/spec.md「事件消息推送」、docs/04-接口契约.md、
docs/05-状态机与业务规则.md §2、tests/CASES.md TC-11-01。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-11-01.py -q
"""

from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

import httpx
import pymysql

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://127.0.0.1:8000/api/v1"
WS_URL = "ws://127.0.0.1:8000/ws"
REPORT_DIR = ROOT / "tests" / "reports"
RUN_TS = datetime.now().strftime("%Y%m%d_%H%M%S")
REPORT_PATH = REPORT_DIR / f"run_TC-11-01_{RUN_TS}.md"

EVENT_ID = 176
EVENT_NO = "AL-20261216-9007"
ASSIGNEE_ID = 7
ASSIGNEE_NAME = "校门保安亭"
STAFF_ID = 6
STAFF_NAME = "周涛"
TASK_NO_RE = re.compile(r"^TK-\d{8}-\d{4}$")

# 无头 WebSocket 客户端（Node 原生 WebSocket）：连上输出 READY，收到的每条消息以 MSG 前缀输出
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
setTimeout(() => { try { ws.close(); } catch (err) {} setTimeout(() => process.exit(0), 300); }, 12000);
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
            f"# TC-11-01 执行报告（API + WS） {RUN_TS}",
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


def _login(client, username, password):
    resp = client.post("/auth/login", json={"username": username, "password": password})
    body = resp.json() if resp.content else {}
    data = body.get("data") if isinstance(body.get("data"), dict) else {}
    return resp, body, data


class WsClient:
    """通过 node 子进程保持一条 WebSocket 连接，后台线程收集文本行。"""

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


def _parse_messages(lines):
    """把 MSG 行解析为 {type: [envelope, ...]}。"""
    by_type = {}
    for line in lines:
        if not line.startswith("MSG "):
            continue
        payload = line[4:]
        try:
            env = json.loads(payload)
        except Exception:
            continue
        by_type.setdefault(env.get("type"), []).append(env)
    return by_type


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


def test_TC_11_01_accept_task():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-11-01.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    ws = None
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)

        # ---- 登录 admin 与 post-gate ----
        resp_ad, body_ad, data_ad = _login(client, "admin", "Admin@123")
        token_ad = data_ad.get("token")
        resp_pg, body_pg, data_pg = _login(client, "post-gate", "Post@123")
        token_pg = data_pg.get("token")
        headers_ad = {"Authorization": f"Bearer {token_ad}"}
        headers_pg = {"Authorization": f"Bearer {token_pg}"}
        rec.note(
            "登录：admin 与 post-gate",
            f"- admin：HTTP {resp_ad.status_code} code={body_ad.get('code')} user={(data_ad.get('user') or {}).get('username')}\n"
            f"- post-gate：HTTP {resp_pg.status_code} code={body_pg.get('code')} "
            f"user={(data_pg.get('user') or {}).get('username')} areaId={(data_pg.get('user') or {}).get('areaId')}",
        )
        rec.check(
            "admin 与 post-gate 登录 HTTP 200 / code == 0 / token 非空（post-gate user.areaId == 6）",
            resp_ad.status_code == 200
            and body_ad.get("code") == 0
            and isinstance(token_ad, str)
            and len(token_ad) > 0
            and resp_pg.status_code == 200
            and body_pg.get("code") == 0
            and isinstance(token_pg, str)
            and len(token_pg) > 0
            and (data_pg.get("user") or {}).get("areaId") == 6,
            f"admin={resp_ad.status_code}/{body_ad.get('code')} post-gate={resp_pg.status_code}/{body_pg.get('code')} "
            f"pg_user={(data_pg.get('user') or {})}",
        )

        # ---- 前置：事件 176、任务与账号状态 ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT e.id, e.event_no, e.event_type, e.event_level, e.status, "
                "c.id AS camera_id, c.code AS camera_code, c.name AS camera_name, c.area_id, a.name AS area_name "
                "FROM event e JOIN camera c ON c.id = e.camera_id LEFT JOIN area a ON a.id = c.area_id "
                "WHERE e.id = %s",
                (EVENT_ID,),
            )
            event_row = cur.fetchone()
            cur.execute(
                "SELECT id, task_no, status, assignee_id, handler_staff_id, accepted_at, started_at, "
                "submitted_at, finished_at FROM disposal_task WHERE event_id = %s ORDER BY id",
                (EVENT_ID,),
            )
            event_tasks_before = cur.fetchall()
            cur.execute(
                "SELECT id, username, real_name, account_type, area_id, staff_id, status, deleted_at "
                "FROM user WHERE id IN (1, 7) ORDER BY id"
            )
            users = {r["id"]: r for r in cur.fetchall()}
            cur.execute(
                "SELECT r.permissions FROM user_role ur JOIN role r ON r.id = ur.role_id WHERE ur.user_id = %s",
                (ASSIGNEE_ID,),
            )
            assignee_perms = set()
            for row in cur.fetchall():
                perms = row["permissions"]
                if isinstance(perms, (bytes, bytearray)):
                    perms = perms.decode("utf-8", errors="replace")
                if isinstance(perms, str):
                    perms = json.loads(perms)
                assignee_perms |= set(perms or [])
            cur.execute("SELECT id, name, area_id, enabled FROM staff WHERE id = %s", (STAFF_ID,))
            staff_row = cur.fetchone()

        rec.note(
            "前置：事件 176、账号与值守人基线",
            f"- event(176)：`{json.dumps(event_row, ensure_ascii=False, default=str)}`\n"
            f"- event(176) 现有任务：`{json.dumps(event_tasks_before, ensure_ascii=False, default=str)}`\n"
            f"- user(1/admin)：`{json.dumps(users.get(1), ensure_ascii=False, default=str)}`\n"
            f"- user(7/post-gate)：`{json.dumps(users.get(7), ensure_ascii=False, default=str)}`\n"
            f"- post-gate 权限点：`{sorted(assignee_perms)}`\n"
            f"- staff(6)：`{json.dumps(staff_row, ensure_ascii=False, default=str)}`",
        )
        rec.check(
            "前置：事件 176 为 AL-20261216-9007 / illegal_park / high / CAM-06 / 区域 6 校门，状态为 pending_dispatch（单独运行）或 pending_accept（run_all 中 TC-06-01 之后）",
            event_row is not None
            and event_row.get("event_no") == EVENT_NO
            and event_row.get("event_type") == "illegal_park"
            and event_row.get("event_level") == "high"
            and event_row.get("camera_id") == 6
            and event_row.get("camera_code") == "CAM-06"
            and event_row.get("camera_name") == "校门东侧 单行通道"
            and event_row.get("area_id") == 6
            and event_row.get("area_name") == "校门"
            and event_row.get("status") in ("pending_dispatch", "pending_accept"),
            f"event={event_row}",
        )
        rec.check(
            "前置：post-gate(id=7, post, area 6, real_name 校门保安亭, status=1, deleted_at=NULL) 具备 task:handle；staff(6)=周涛 / area_id=6 / enabled=1",
            users.get(7, {}).get("account_type") == "post"
            and users.get(7, {}).get("area_id") == 6
            and users.get(7, {}).get("real_name") == ASSIGNEE_NAME
            and users.get(7, {}).get("status") == 1
            and users.get(7, {}).get("deleted_at") is None
            and "task:handle" in assignee_perms
            and staff_row is not None
            and staff_row.get("name") == STAFF_NAME
            and staff_row.get("area_id") == 6
            and staff_row.get("enabled") == 1,
            f"post-gate={users.get(7)} perms={sorted(assignee_perms)} staff={staff_row}",
        )

        # ---- 前置：若事件 176 仍为 pending_dispatch，则由 admin 人工指派给 post-gate 建立待接收任务 ----
        setup_required = event_row is not None and event_row.get("status") == "pending_dispatch"
        if setup_required:
            setup_body = {"eventId": EVENT_ID, "assigneeId": ASSIGNEE_ID}
            resp_setup = client.post("/tasks", json=setup_body, headers=headers_ad)
            body_setup = resp_setup.json() if resp_setup.content else {}
            data_setup = body_setup.get("data") if isinstance(body_setup.get("data"), dict) else {}
            rec.note(
                "前置（单独运行）：admin 人工指派事件 176 给 post-gate",
                f"- 请求：`POST {BASE}/tasks` body=`{json.dumps(setup_body, ensure_ascii=False)}`\n"
                f"- 响应：HTTP {resp_setup.status_code} body=`{resp_setup.text[:800]}`",
            )
            rec.check(
                "前置：admin 人工指派返回 HTTP 200 / code == 0 / data.eventStatus == pending_accept / data.assigneeId == 7",
                resp_setup.status_code == 200
                and body_setup.get("code") == 0
                and data_setup.get("eventStatus") == "pending_accept"
                and data_setup.get("assigneeId") == ASSIGNEE_ID,
                f"status={resp_setup.status_code} body={resp_setup.text[:500]}",
            )

        # ---- 取当前 pending_accept 任务 ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, task_no, status, assignee_id, assigner_id, handler_staff_id, "
                "accepted_at, started_at, submitted_at, finished_at, created_at "
                "FROM disposal_task WHERE event_id = %s AND status = 'pending_accept' AND assignee_id = %s "
                "ORDER BY id DESC LIMIT 1",
                (EVENT_ID, ASSIGNEE_ID),
            )
            pending_task = cur.fetchone()
            cur.execute("SELECT status FROM event WHERE id = %s", (EVENT_ID,))
            event_status_pre = (cur.fetchone() or {}).get("status")

        rec.note(
            "前置：待接收任务",
            f"- event.status={event_status_pre}；pending_task=`{json.dumps(pending_task, ensure_ascii=False, default=str)}`",
        )
        rec.check(
            "前置：事件 176 为 pending_accept，存在承接账号为 post-gate 的 pending_accept 任务（taskNo 匹配 ^TK-\\d{8}-\\d{4}$）",
            event_status_pre == "pending_accept"
            and pending_task is not None
            and pending_task.get("status") == "pending_accept"
            and pending_task.get("assignee_id") == ASSIGNEE_ID
            and TASK_NO_RE.match(str(pending_task.get("task_no"))) is not None,
            f"event_status={event_status_pre} pending_task={pending_task}",
        )
        task_id = int(pending_task["id"]) if pending_task else None
        task_no = pending_task.get("task_no") if pending_task else None

        # ---- 接单前计数 ----
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM event")
            event_total_before = int(cur.fetchone()["c"])
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task")
            task_total_before = int(cur.fetchone()["c"])
            cur.execute("SELECT COUNT(*) AS c FROM task_progress")
            progress_total_before = int(cur.fetchone()["c"])
            cur.execute("SELECT COUNT(*) AS c FROM task_progress WHERE task_id = %s", (task_id,))
            task_progress_before = int(cur.fetchone()["c"])
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_total_before = int(cur.fetchone()["c"])
            cur.execute("SELECT COUNT(*) AS c FROM event_review")
            review_total_before = int(cur.fetchone()["c"])
        rec.note(
            "接单前计数",
            f"- event={event_total_before} disposal_task={task_total_before} task_progress={progress_total_before} "
            f"(该任务 {task_progress_before}) system_log={log_total_before} event_review={review_total_before}",
        )
        rec.check(
            "前置：该任务接单前 task_progress 恰为 1 条（仅 create）",
            task_progress_before == 1,
            f"task_progress_before={task_progress_before}",
        )

        # ---- ② 先建立 post-gate 的 WS 连接 ----
        ws = WsClient(token_pg)
        ready = ws.wait_for(lambda line: line == "READY", timeout=6.0)
        rec.note(
            "② post-gate WebSocket 握手",
            f"- 端点：`{WS_URL}?token=<post-gate jwt>`\n"
            f"- 握手结果：`{ready}`；已收集行：`{ws.snapshot()}`",
        )
        rec.check(
            "② post-gate 携带 token 建立 WS 连接成功（收到 READY）",
            ready == "READY",
            f"lines={ws.snapshot()}",
        )

        # ---- ① 发起接单 ----
        req_body = {"staffId": STAFF_ID}
        t_before = datetime.now().astimezone()
        resp = client.post(f"/tasks/{task_id}/accept", json=req_body, headers=headers_pg)
        t_after = datetime.now().astimezone()
        body = resp.json() if resp.content else {}
        data = body.get("data") if isinstance(body.get("data"), dict) else {}
        rec.note(
            "① POST /tasks/{taskId}/accept 接单请求与响应",
            f"- 请求：`POST {BASE}/tasks/{task_id}/accept` body=`{json.dumps(req_body, ensure_ascii=False)}`（Bearer post-gate）\n"
            f"- 响应：HTTP {resp.status_code}\n"
            f"- body：`{resp.text[:1500]}`",
        )
        rec.check(
            "① POST /tasks/{taskId}/accept 返回 HTTP 200 / code == 0 / message == \"ok\"",
            resp.status_code == 200 and body.get("code") == 0 and body.get("message") == "ok",
            f"status={resp.status_code} body={resp.text[:500]}",
        )
        accepted_at = _parse_iso(data.get("acceptedAt"))
        rec.check(
            "① data 恰好 6 键 taskId/status/eventStatus/handlerStaffId/handlerStaffName/acceptedAt 且值符合接单结果",
            set(data.keys()) == {"taskId", "status", "eventStatus", "handlerStaffId", "handlerStaffName", "acceptedAt"}
            and data.get("taskId") == task_id
            and data.get("status") == "processing"
            and data.get("eventStatus") == "processing"
            and data.get("handlerStaffId") == STAFF_ID
            and data.get("handlerStaffName") == STAFF_NAME,
            f"data={data}",
        )
        rec.check(
            "① data.acceptedAt 为带 +08:00 的 ISO 时间且落在请求时刻 ±10 秒内",
            accepted_at is not None
            and accepted_at.tzinfo is not None
            and str(data.get("acceptedAt", "")).endswith("+08:00")
            and (t_before - timedelta(seconds=10)) <= accepted_at <= (t_after + timedelta(seconds=10)),
            f"acceptedAt={data.get('acceptedAt')} before={t_before.isoformat()} after={t_after.isoformat()}",
        )

        # ---- ② WS 收到 event.updated（且不收到 task.assigned） ----
        line_updated = ws.wait_for(
            lambda line: line.startswith("MSG ") and '"event.updated"' in line, timeout=6.0
        )
        time.sleep(0.3)
        ws_lines = ws.snapshot()
        by_type = _parse_messages(ws_lines)
        rec.note(
            "② post-gate WS 收到的消息",
            f"- 原始行：`{json.dumps(ws_lines, ensure_ascii=False)}`",
        )
        updated_envs = by_type.get("event.updated") or []
        updated_env = updated_envs[0] if updated_envs else {}
        updated_data = updated_env.get("data") if isinstance(updated_env.get("data"), dict) else {}
        rec.check(
            "② WS 收到 event.updated 信封（type/data/ts，ts 为带时区 ISO 时间）",
            line_updated is not None
            and len(updated_envs) == 1
            and isinstance(updated_data, dict)
            and _parse_iso(updated_env.get("ts")) is not None
            and str(updated_env.get("ts", "")).endswith("+08:00"),
            f"envelopes={updated_envs}",
        )
        rec.check(
            "② event.updated.data 恰好 6 键：eventId=176 / eventNo=AL-20261216-9007 / status=processing / statusLabel=处理中 / eventType=illegal_park / eventLabel=违停",
            set(updated_data.keys()) == {"eventId", "eventNo", "status", "statusLabel", "eventType", "eventLabel"}
            and updated_data.get("eventId") == EVENT_ID
            and updated_data.get("eventNo") == EVENT_NO
            and updated_data.get("status") == "processing"
            and updated_data.get("statusLabel") == "处理中"
            and updated_data.get("eventType") == "illegal_park"
            and updated_data.get("eventLabel") == "违停",
            f"updated_data={updated_data}",
        )
        rec.check(
            "② 接单不推送 task.assigned（连接未收到该类型消息）",
            len(by_type.get("task.assigned") or []) == 0,
            f"by_type={ {k: len(v) for k, v in by_type.items()} }",
        )

        # ---- ③ 事件详情与任务详情 ----
        resp_ev = client.get(f"/events/{EVENT_ID}", headers=headers_ad)
        body_ev = resp_ev.json() if resp_ev.content else {}
        data_ev = body_ev.get("data") if isinstance(body_ev.get("data"), dict) else {}
        rec.note(
            "③ GET /events/176 响应摘要",
            f"- HTTP {resp_ev.status_code} code={body_ev.get('code')} "
            f"status={data_ev.get('status')} statusLabel={data_ev.get('statusLabel')}",
        )
        rec.check(
            "③ GET /events/176 返回 data.status == processing、data.statusLabel == 处理中",
            resp_ev.status_code == 200
            and body_ev.get("code") == 0
            and data_ev.get("status") == "processing"
            and data_ev.get("statusLabel") == "处理中",
            f"status={resp_ev.status_code} data={data_ev}",
        )

        resp_tk = client.get(f"/tasks/{task_id}", headers=headers_ad)
        body_tk = resp_tk.json() if resp_tk.content else {}
        data_tk = body_tk.get("data") if isinstance(body_tk.get("data"), dict) else {}
        progress = data_tk.get("progress") or []
        first_prog = progress[0] if progress else {}
        accept_prog = progress[1] if len(progress) > 1 else {}
        event_summary = data_tk.get("event") if isinstance(data_tk.get("event"), dict) else {}
        rec.note(
            "③ GET /tasks/{taskId} 响应摘要",
            f"- HTTP {resp_tk.status_code} code={body_tk.get('code')}\n"
            f"- task：`{json.dumps({k: data_tk.get(k) for k in ('id', 'taskNo', 'title', 'status', 'statusLabel', 'assigneeName', 'handlerStaffId', 'handlerStaffName', 'acceptedAt')}, ensure_ascii=False)}`\n"
            f"- event：`{json.dumps(event_summary, ensure_ascii=False)}`\n"
            f"- progress：`{json.dumps(progress, ensure_ascii=False)}`",
        )
        rec.check(
            "③ 任务详情任务字段正确（status=processing / statusLabel=处理中 / handlerStaffId=6 / handlerStaffName=周涛 / acceptedAt 与响应相差 < 2 秒）",
            resp_tk.status_code == 200
            and body_tk.get("code") == 0
            and data_tk.get("id") == task_id
            and data_tk.get("taskNo") == task_no
            and data_tk.get("status") == "processing"
            and data_tk.get("statusLabel") == "处理中"
            and data_tk.get("handlerStaffId") == STAFF_ID
            and data_tk.get("handlerStaffName") == STAFF_NAME
            and _parse_iso(data_tk.get("acceptedAt")) is not None
            and accepted_at is not None
            and abs((_parse_iso(data_tk.get("acceptedAt")) - accepted_at).total_seconds()) < 2,
            f"data={data_tk}",
        )
        rec.check(
            "③ 任务详情 event 摘要：eventNo=AL-20261216-9007 / eventStatus=processing / eventStatusLabel=处理中",
            event_summary.get("id") == EVENT_ID
            and event_summary.get("eventNo") == EVENT_NO
            and event_summary.get("eventType") == "illegal_park"
            and event_summary.get("eventLabel") == "违停"
            and event_summary.get("eventStatus") == "processing"
            and event_summary.get("eventStatusLabel") == "处理中",
            f"event_summary={event_summary}",
        )
        rec.check(
            "③ 任务详情 progress 长度 2：首条 create；末条 accept / actionLabel=接单 / fromStatus=pending_accept / fromStatusLabel=待接收 / toStatus=processing / toStatusLabel=处理中 / operatorId=7 / operatorName=校门保安亭 / staffId=6 / staffName=周涛 / content=null / createdAt 带 +08:00",
            len(progress) == 2
            and first_prog.get("action") == "create"
            and accept_prog.get("action") == "accept"
            and accept_prog.get("actionLabel") == "接单"
            and accept_prog.get("fromStatus") == "pending_accept"
            and accept_prog.get("fromStatusLabel") == "待接收"
            and accept_prog.get("toStatus") == "processing"
            and accept_prog.get("toStatusLabel") == "处理中"
            and accept_prog.get("operatorId") == 7
            and accept_prog.get("operatorName") == ASSIGNEE_NAME
            and accept_prog.get("staffId") == STAFF_ID
            and accept_prog.get("staffName") == STAFF_NAME
            and accept_prog.get("content") is None
            and _parse_iso(accept_prog.get("createdAt")) is not None
            and str(accept_prog.get("createdAt", "")).endswith("+08:00"),
            f"progress={progress}",
        )
        rec.check(
            "③ 任务详情 feedbacks == []",
            data_tk.get("feedbacks") == [],
            f"feedbacks={data_tk.get('feedbacks')}",
        )

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM event")
            event_total_after = int(cur.fetchone()["c"])
            cur.execute("SELECT id, event_no, status, updated_at FROM event WHERE id = %s", (EVENT_ID,))
            event_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task")
            task_total_after = int(cur.fetchone()["c"])
            cur.execute("SELECT * FROM disposal_task WHERE id = %s", (task_id,))
            task_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM task_progress")
            progress_total_after = int(cur.fetchone()["c"])
            cur.execute("SELECT * FROM task_progress WHERE task_id = %s ORDER BY id", (task_id,))
            progress_rows = cur.fetchall()
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_total_after = int(cur.fetchone()["c"])
            cur.execute(
                "SELECT * FROM system_log WHERE module = 'task' AND action = 'task.accept' AND target_id = %s ORDER BY id",
                (str(task_id),),
            )
            log_rows = cur.fetchall()
            cur.execute("SELECT COUNT(*) AS c FROM event_review")
            review_total_after = int(cur.fetchone()["c"])

        rec.note(
            "数据库：接单后的行数据",
            f"- 计数：event={event_total_after} disposal_task={task_total_after} "
            f"task_progress={progress_total_after} system_log={log_total_after} event_review={review_total_after}\n"
            f"- event(176) 后：`{json.dumps(event_after, ensure_ascii=False, default=str)}`\n"
            f"- disposal_task(接单后)：`{json.dumps(task_after, ensure_ascii=False, default=str)}`\n"
            f"- task_progress(该任务)：`{json.dumps(progress_rows, ensure_ascii=False, default=str)}`\n"
            f"- system_log(该任务 task.accept)：`{json.dumps(log_rows, ensure_ascii=False, default=str)}`",
        )
        rec.check(
            "DB：event 总数仍 13、事件 176 status == processing",
            event_total_after == 13
            and event_after is not None
            and event_after.get("status") == "processing",
            f"event_total={event_total_after} event={event_after}",
        )
        rec.check(
            "DB：disposal_task 总数较执行前不变，任务 status=processing / assignee_id=7 / handler_staff_id=6 / accepted_at 与 started_at 非空且一致 / submitted_at 与 finished_at 为 NULL",
            task_total_after == task_total_before
            and task_after is not None
            and task_after.get("status") == "processing"
            and task_after.get("assignee_id") == ASSIGNEE_ID
            and task_after.get("handler_staff_id") == STAFF_ID
            and task_after.get("accepted_at") is not None
            and task_after.get("started_at") is not None
            and task_after.get("accepted_at") == task_after.get("started_at")
            and task_after.get("submitted_at") is None
            and task_after.get("finished_at") is None,
            f"task_total={task_total_after} task={task_after}",
        )
        rec.check(
            "DB：task_progress 总数较执行前 +1，新增 1 行 action=accept / task_id=taskId / operator_id=7 / staff_id=6 / from_status=pending_accept / to_status=processing / content=NULL",
            progress_total_after == progress_total_before + 1
            and len(progress_rows) == 2
            and progress_rows[1].get("task_id") == task_id
            and progress_rows[1].get("action") == "accept"
            and progress_rows[1].get("operator_id") == 7
            and progress_rows[1].get("staff_id") == STAFF_ID
            and progress_rows[1].get("from_status") == "pending_accept"
            and progress_rows[1].get("to_status") == "processing"
            and progress_rows[1].get("content") is None,
            f"progress_total={progress_total_after} rows={progress_rows}",
        )
        log_row = log_rows[0] if log_rows else {}
        detail_obj = _log_detail(log_row.get("detail")) if log_row else {}
        rec.check(
            "DB：system_log 总数较执行前 +1，新增 1 行 module=task / action=task.accept / user_id=7 / target_type=task / target_id=taskId / success=1",
            log_total_after == log_total_before + 1
            and len(log_rows) == 1
            and log_row.get("module") == "task"
            and log_row.get("action") == "task.accept"
            and log_row.get("user_id") == 7
            and log_row.get("target_type") == "task"
            and log_row.get("target_id") == str(task_id)
            and log_row.get("success") == 1,
            f"log_total={log_total_after} rows={log_rows}",
        )
        rec.check(
            "DB：task.accept detail 含 fromStatus=pending_accept / toStatus=processing / handlerStaffId=6",
            detail_obj.get("fromStatus") == "pending_accept"
            and detail_obj.get("toStatus") == "processing"
            and detail_obj.get("handlerStaffId") == STAFF_ID,
            f"detail={detail_obj} raw={log_row.get('detail')}",
        )
        rec.check(
            "DB：event_review 总数不变（接单不写复核记录）",
            review_total_after == review_total_before,
            f"before={review_total_before} after={review_total_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if ws is not None:
            ws.stop()
        client.close()
        if conn is not None:
            conn.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)
        print(f"REPORT={REPORT_PATH}")
        print(f"RESULT {rec.passed} PASS / {rec.failed} FAIL")
    assert rec.failed == 0, f"{rec.failed} assertion(s) failed"
