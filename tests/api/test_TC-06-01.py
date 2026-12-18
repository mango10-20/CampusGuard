r"""TC-06-01 人工指派（API + WebSocket 部分）：admin 对 pending_dispatch 事件 176
指派给校门岗位账号 id=7，校验任务生成、事件转 pending_accept、task.assigned 推送与日志落库。

断言来源：openspec/specs/task-dispatch/spec.md「人工指派任务」及「管理员对待派发事件
人工指派成功」Scenario、openspec/specs/realtime-push/spec.md「任务派发消息推送」、
docs/04-接口契约.md、docs/05-状态机与业务规则.md §1.8、docs/course/测试用例表.md
TC-06-01、tests/CASES.md TC-06-01。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-06-01.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-06-01_{RUN_TS}.md"

EVENT_ID = 176
EVENT_NO = "AL-20261216-9007"
ASSIGNEE_ID = 7
EXPECTED_TITLE = "校门东侧 单行通道 违停核查"
TASK_NO_RE = re.compile(r"^TK-\d{8}-\d{4}$")

# 无头 WebSocket 客户端（Node 22 原生 WebSocket）：连上输出 READY，收到的每条消息以 MSG 前缀输出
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
            f"# TC-06-01 执行报告（API + WS） {RUN_TS}",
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
            lines = self.snapshot()
            for line in lines:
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


def test_TC_06_01_manual_assign():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-06-01.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    ws = None
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM event")
            event_total_before = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task")
            task_total_before = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM task_progress")
            progress_total_before = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_total_before = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM event_review")
            review_total_before = cur.fetchone()["c"]
            cur.execute(
                "SELECT e.id, e.event_no, e.event_type, e.event_level, e.status, "
                "c.id AS camera_id, c.code AS camera_code, c.name AS camera_name, c.area_id, a.name AS area_name "
                "FROM event e JOIN camera c ON c.id = e.camera_id LEFT JOIN area a ON a.id = c.area_id "
                "WHERE e.id = %s",
                (EVENT_ID,),
            )
            event_row = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task WHERE event_id = %s", (EVENT_ID,))
            event_tasks_before = cur.fetchone()["c"]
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

        rec.note(
            "前置：事件 176 与账号基线",
            f"- 计数：event={event_total_before} disposal_task={task_total_before} "
            f"task_progress={progress_total_before} system_log={log_total_before} event_review={review_total_before}\n"
            f"- event(176)：`{json.dumps(event_row, ensure_ascii=False, default=str)}`\n"
            f"- event(176) 现有任务数：{event_tasks_before}\n"
            f"- user(1/admin)：`{json.dumps(users.get(1), ensure_ascii=False, default=str)}`\n"
            f"- user(7/post-gate)：`{json.dumps(users.get(7), ensure_ascii=False, default=str)}`\n"
            f"- post-gate 权限点：`{sorted(assignee_perms)}`",
        )
        rec.check(
            "前置：event 总数 13（单独基线 disposal_task/task_progress/system_log 为 5/15/126，回归顺序执行时以执行前计数为基准）",
            event_total_before == 13,
            f"event={event_total_before} task={task_total_before} "
            f"progress={progress_total_before} log={log_total_before}",
        )
        rec.check(
            "前置：事件 176 为 AL-20261216-9007 / illegal_park / high / pending_dispatch / CAM-06 / 区域 6 校门，且无任务",
            event_row is not None
            and event_row.get("event_no") == EVENT_NO
            and event_row.get("event_type") == "illegal_park"
            and event_row.get("event_level") == "high"
            and event_row.get("status") == "pending_dispatch"
            and event_row.get("camera_id") == 6
            and event_row.get("camera_code") == "CAM-06"
            and event_row.get("camera_name") == "校门东侧 单行通道"
            and event_row.get("area_id") == 6
            and event_row.get("area_name") == "校门"
            and event_tasks_before == 0,
            f"event={event_row} tasks_before={event_tasks_before}",
        )
        rec.check(
            "前置：admin(id=1, personal, staff_id=null, status=1)；post-gate(id=7, post, area 6, real_name 校门保安亭, status=1) 具备 task:handle",
            users.get(1, {}).get("account_type") == "personal"
            and users.get(1, {}).get("staff_id") is None
            and users.get(1, {}).get("status") == 1
            and users.get(7, {}).get("account_type") == "post"
            and users.get(7, {}).get("area_id") == 6
            and users.get(7, {}).get("real_name") == "校门保安亭"
            and users.get(7, {}).get("status") == 1
            and users.get(7, {}).get("deleted_at") is None
            and "task:handle" in assignee_perms,
            f"admin={users.get(1)} post-gate={users.get(7)} perms={sorted(assignee_perms)}",
        )

        # ---- 登录 ----
        resp_ad, body_ad, data_ad = _login(client, "admin", "Admin@123")
        token_ad = data_ad.get("token")
        resp_pg, body_pg, data_pg = _login(client, "post-gate", "Post@123")
        token_pg = data_pg.get("token")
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

        # ---- ① 发起人工指派 ----
        req_body = {"eventId": EVENT_ID, "assigneeId": ASSIGNEE_ID}
        t_before = datetime.now().astimezone()
        resp = client.post("/tasks", json=req_body, headers={"Authorization": f"Bearer {token_ad}"})
        t_after = datetime.now().astimezone()
        body = resp.json() if resp.content else {}
        data = body.get("data") if isinstance(body.get("data"), dict) else {}
        rec.note(
            "① POST /tasks 人工指派请求与响应",
            f"- 请求：`POST {BASE}/tasks` body=`{json.dumps(req_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp.status_code}\n"
            f"- body：`{resp.text[:1500]}`",
        )
        rec.check(
            "① POST /tasks 返回 HTTP 200 / code == 0 / message == \"ok\"",
            resp.status_code == 200 and body.get("code") == 0 and body.get("message") == "ok",
            f"status={resp.status_code} body={resp.text[:500]}",
        )
        task_id = data.get("taskId")
        task_no = data.get("taskNo")
        deadline = _parse_iso(data.get("deadline"))
        rec.check(
            "① data.taskId 为正整数、data.taskNo 匹配 ^TK-\\d{8}-\\d{4}$",
            isinstance(task_id, int)
            and task_id > 0
            and isinstance(task_no, str)
            and TASK_NO_RE.match(task_no) is not None,
            f"taskId={task_id!r} taskNo={task_no!r}",
        )
        rec.check(
            "① data.eventId == 176、eventStatus == pending_accept、assigneeId == 7、assigneeName == 校门保安亭",
            data.get("eventId") == EVENT_ID
            and data.get("eventStatus") == "pending_accept"
            and data.get("assigneeId") == ASSIGNEE_ID
            and data.get("assigneeName") == "校门保安亭",
            f"data={data}",
        )
        rec.check(
            "① data.deadline 为带 +08:00 的 ISO 时间且在请求时刻 +30 分钟 ±120 秒内",
            deadline is not None
            and deadline.tzinfo is not None
            and str(data.get("deadline", "")).endswith("+08:00")
            and (t_before + timedelta(minutes=30) - timedelta(seconds=120))
            <= deadline
            <= (t_after + timedelta(minutes=30) + timedelta(seconds=120)),
            f"deadline={data.get('deadline')} before={t_before.isoformat()} after={t_after.isoformat()}",
        )

        # ---- ② WS 收到 task.assigned 与 event.updated ----
        line_assigned = ws.wait_for(
            lambda line: line.startswith("MSG ") and '"task.assigned"' in line, timeout=6.0
        )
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
        assigned_envs = by_type.get("task.assigned") or []
        assigned_env = assigned_envs[0] if assigned_envs else {}
        assigned_data = assigned_env.get("data") if isinstance(assigned_env.get("data"), dict) else {}
        rec.check(
            "② WS 收到 task.assigned 信封（type/data/ts，ts 为带时区 ISO 时间）",
            line_assigned is not None
            and len(assigned_envs) == 1
            and isinstance(assigned_data, dict)
            and _parse_iso(assigned_env.get("ts")) is not None
            and str(assigned_env.get("ts", "")).endswith("+08:00"),
            f"envelopes={assigned_envs}",
        )
        expected_assigned_keys = {
            "taskId",
            "taskNo",
            "eventId",
            "eventNo",
            "title",
            "priority",
            "deadline",
            "status",
            "statusLabel",
            "assigneeId",
        }
        rec.check(
            "② task.assigned.data 恰好 10 键且各字段与新任务一致",
            set(assigned_data.keys()) == expected_assigned_keys
            and assigned_data.get("taskId") == task_id
            and assigned_data.get("taskNo") == task_no
            and assigned_data.get("eventId") == EVENT_ID
            and assigned_data.get("eventNo") == EVENT_NO
            and assigned_data.get("title") == EXPECTED_TITLE
            and assigned_data.get("priority") == "high"
            and assigned_data.get("deadline") == data.get("deadline")
            and assigned_data.get("status") == "pending_accept"
            and assigned_data.get("statusLabel") == "待接收"
            and assigned_data.get("assigneeId") == ASSIGNEE_ID,
            f"assigned_data={assigned_data} response={data}",
        )
        updated_envs = by_type.get("event.updated") or []
        updated_env = updated_envs[0] if updated_envs else {}
        updated_data = updated_env.get("data") if isinstance(updated_env.get("data"), dict) else {}
        rec.check(
            "② 同一连接收到 event.updated（eventId=176 / status=pending_accept / statusLabel=待接收 / eventType=illegal_park / eventLabel=违停）",
            line_updated is not None
            and len(updated_envs) == 1
            and updated_data.get("eventId") == EVENT_ID
            and updated_data.get("eventNo") == EVENT_NO
            and updated_data.get("status") == "pending_accept"
            and updated_data.get("statusLabel") == "待接收"
            and updated_data.get("eventType") == "illegal_park"
            and updated_data.get("eventLabel") == "违停",
            f"updated_data={updated_data}",
        )

        # ---- ③ 事件详情与任务详情 ----
        headers_ad = {"Authorization": f"Bearer {token_ad}"}
        resp_ev = client.get(f"/events/{EVENT_ID}", headers=headers_ad)
        body_ev = resp_ev.json() if resp_ev.content else {}
        data_ev = body_ev.get("data") if isinstance(body_ev.get("data"), dict) else {}
        rec.note(
            "③ GET /events/176 响应摘要",
            f"- HTTP {resp_ev.status_code} code={body_ev.get('code')} "
            f"status={data_ev.get('status')} statusLabel={data_ev.get('statusLabel')}",
        )
        rec.check(
            "③ GET /events/176 返回 data.status == pending_accept、data.statusLabel == 待接收",
            resp_ev.status_code == 200
            and body_ev.get("code") == 0
            and data_ev.get("status") == "pending_accept"
            and data_ev.get("statusLabel") == "待接收",
            f"status={resp_ev.status_code} data={data_ev}",
        )

        resp_tk = client.get(f"/tasks/{task_id}", headers=headers_ad)
        body_tk = resp_tk.json() if resp_tk.content else {}
        data_tk = body_tk.get("data") if isinstance(body_tk.get("data"), dict) else {}
        progress = data_tk.get("progress") or []
        first_prog = progress[0] if progress else {}
        event_summary = data_tk.get("event") if isinstance(data_tk.get("event"), dict) else {}
        rec.note(
            "③ GET /tasks/{taskId} 响应摘要",
            f"- HTTP {resp_tk.status_code} code={body_tk.get('code')}\n"
            f"- task：`{json.dumps({k: data_tk.get(k) for k in ('id', 'taskNo', 'title', 'priority', 'status', 'statusLabel', 'assigneeName', 'assignerName', 'handlerStaffId', 'handlerStaffName', 'overdue')}, ensure_ascii=False)}`\n"
            f"- event：`{json.dumps(event_summary, ensure_ascii=False)}`\n"
            f"- progress：`{json.dumps(progress, ensure_ascii=False)}`",
        )
        rec.check(
            "③ 任务详情任务字段正确（taskNo/status/statusLabel/assigneeName/assignerName/title/priority/overdue=false）",
            resp_tk.status_code == 200
            and body_tk.get("code") == 0
            and data_tk.get("taskNo") == task_no
            and data_tk.get("status") == "pending_accept"
            and data_tk.get("statusLabel") == "待接收"
            and data_tk.get("assigneeName") == "校门保安亭"
            and data_tk.get("assignerName") == "张伟"
            and data_tk.get("title") == EXPECTED_TITLE
            and data_tk.get("priority") == "high"
            and data_tk.get("overdue") is False,
            f"data={data_tk}",
        )
        rec.check(
            "③ 任务详情 event 摘要：eventNo=AL-20261216-9007、eventStatus=pending_accept、eventStatusLabel=待接收",
            event_summary.get("id") == EVENT_ID
            and event_summary.get("eventNo") == EVENT_NO
            and event_summary.get("eventType") == "illegal_park"
            and event_summary.get("eventLabel") == "违停"
            and event_summary.get("eventStatus") == "pending_accept"
            and event_summary.get("eventStatusLabel") == "待接收"
            and event_summary.get("cameraName") == "校门东侧 单行通道"
            and event_summary.get("regionName") == "校门",
            f"event_summary={event_summary}",
        )
        rec.check(
            "③ 任务详情 progress 长度 1：action=create / actionLabel=生成任务 / fromStatus=null / toStatus=pending_accept / operatorId=1 / operatorName=张伟 / staffId=null / staffName=null",
            len(progress) == 1
            and first_prog.get("action") == "create"
            and first_prog.get("actionLabel") == "生成任务"
            and first_prog.get("fromStatus") is None
            and first_prog.get("toStatus") == "pending_accept"
            and first_prog.get("toStatusLabel") == "待接收"
            and first_prog.get("operatorId") == 1
            and first_prog.get("operatorName") == "张伟"
            and first_prog.get("staffId") is None
            and first_prog.get("staffName") is None,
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
            event_total_after = cur.fetchone()["c"]
            cur.execute(
                "SELECT id, event_no, status, updated_at FROM event WHERE id = %s", (EVENT_ID,)
            )
            event_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task")
            task_total_after = cur.fetchone()["c"]
            cur.execute("SELECT * FROM disposal_task WHERE id = %s", (task_id,))
            task_row = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM task_progress")
            progress_total_after = cur.fetchone()["c"]
            cur.execute("SELECT * FROM task_progress WHERE task_id = %s ORDER BY id", (task_id,))
            progress_rows = cur.fetchall()
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_total_after = cur.fetchone()["c"]
            cur.execute(
                "SELECT * FROM system_log WHERE module = 'task' AND action = 'task.assign' ORDER BY id"
            )
            log_rows = cur.fetchall()
            cur.execute("SELECT COUNT(*) AS c FROM event_review")
            review_total_after = cur.fetchone()["c"]

        rec.note(
            "数据库：指派后的行数据",
            f"- 计数：event={event_total_after} disposal_task={task_total_after} "
            f"task_progress={progress_total_after} system_log={log_total_after} event_review={review_total_after}\n"
            f"- event(176) 后：`{json.dumps(event_after, ensure_ascii=False, default=str)}`\n"
            f"- disposal_task 新行：`{json.dumps(task_row, ensure_ascii=False, default=str)}`\n"
            f"- task_progress 新行：`{json.dumps(progress_rows, ensure_ascii=False, default=str)}`\n"
            f"- system_log 新行：`{json.dumps(log_rows, ensure_ascii=False, default=str)}`",
        )
        rec.check(
            "DB：event 总数仍 13、事件 176 status == pending_accept",
            event_total_after == 13
            and event_after is not None
            and event_after.get("status") == "pending_accept",
            f"event_total={event_total_after} event={event_after}",
        )
        rec.check(
            "DB：disposal_task 总数较执行前 +1，新增 1 行 id == taskId 且字段符合默认规则",
            task_total_after == task_total_before + 1
            and task_row is not None
            and task_row.get("id") == task_id
            and task_row.get("event_id") == EVENT_ID
            and task_row.get("assignee_id") == ASSIGNEE_ID
            and task_row.get("assigner_id") == 1
            and task_row.get("status") == "pending_accept"
            and task_row.get("priority") == "high"
            and task_row.get("title") == EXPECTED_TITLE
            and isinstance(task_row.get("content"), str)
            and len(task_row.get("content")) > 0
            and task_row.get("created_at") is not None
            and task_row.get("accepted_at") is None
            and task_row.get("started_at") is None
            and task_row.get("submitted_at") is None
            and task_row.get("finished_at") is None
            and task_row.get("handler_staff_id") is None,
            f"task_total={task_total_after} task_row={task_row}",
        )
        rec.check(
            "DB：disposal_task.deadline 与响应 data.deadline 相差 < 2 秒",
            deadline is not None
            and task_row is not None
            and task_row.get("deadline") is not None
            and abs((task_row["deadline"] - deadline.replace(tzinfo=None)).total_seconds()) < 2,
            f"db={task_row.get('deadline') if task_row else None} resp={data.get('deadline')}",
        )
        first_row = progress_rows[0] if progress_rows else {}
        rec.check(
            "DB：task_progress 总数较执行前 +1，新增 1 行 action=create / task_id=taskId / operator_id=1 / staff_id=NULL / from_status=NULL / to_status=pending_accept / content 非空",
            progress_total_after == progress_total_before + 1
            and len(progress_rows) == 1
            and first_row.get("task_id") == task_id
            and first_row.get("action") == "create"
            and first_row.get("operator_id") == 1
            and first_row.get("staff_id") is None
            and first_row.get("from_status") is None
            and first_row.get("to_status") == "pending_accept"
            and isinstance(first_row.get("content"), str)
            and len(first_row.get("content")) > 0,
            f"progress_total={progress_total_after} rows={progress_rows}",
        )
        log_row = log_rows[0] if log_rows else {}
        detail_obj = _log_detail(log_row.get("detail")) if log_row else {}
        rec.check(
            "DB：system_log 总数较执行前 +1，新增 1 行 module=task / action=task.assign / user_id=1 / target_type=task / target_id=taskId / success=1",
            log_total_after == log_total_before + 1
            and len(log_rows) == 1
            and log_row.get("module") == "task"
            and log_row.get("action") == "task.assign"
            and log_row.get("user_id") == 1
            and log_row.get("target_type") == "task"
            and log_row.get("target_id") == str(task_id)
            and log_row.get("success") == 1,
            f"log_total={log_total_after} rows={log_rows}",
        )
        rec.check(
            "DB：task.assign detail 含 fromStatus=pending_dispatch / toStatus=pending_accept / taskNo / assigneeId=7 / eventId=176",
            detail_obj.get("fromStatus") == "pending_dispatch"
            and detail_obj.get("toStatus") == "pending_accept"
            and detail_obj.get("taskNo") == task_no
            and detail_obj.get("assigneeId") == ASSIGNEE_ID
            and detail_obj.get("eventId") == EVENT_ID,
            f"detail={detail_obj} raw={log_row.get('detail')}",
        )
        rec.check(
            "DB：event_review 总数不变（人工指派不写复核记录）",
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
