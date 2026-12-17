r"""TC-IT-03 消息受众（API + WebSocket）：task.assigned 只给承接账号、task.unassigned 只给 task:dispatch、区域消息不越界。

阶段 A：对一条无任务的 pending_dispatch 事件人工指派给岗位账号 P，P 收到 task.assigned
与 event.updated；admin 只收 event.updated；post-lab（区域 2）两者都不收。
阶段 B：将某待复核事件区域的岗位账号 P2 临时停用后 admin 复核有效，派发失败推
task.unassigned 给 admin（task:dispatch）与 event.updated；post-lab 与 P 均不收到
task.unassigned，post-lab 也不收到该事件的 event.updated。

断言来源：openspec/specs/realtime-push/spec.md「任务派发消息推送」「事件消息推送」、
docs/04 §9、tests/CASES.md TC-IT-03。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-IT-03.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-IT-03_{RUN_TS}.md"

OBSERVER_USERNAME = "post-lab"
OBSERVER_AREA_ID = 2
TASK_NO_RE = re.compile(r"^TK-\d{8}-\d{4}$")
EVENT_LABELS = {
    "fire": "明火",
    "smoke": "烟雾",
    "fall": "跌倒",
    "intrusion": "禁区入侵",
    "illegal_park": "违停",
    "fire_lane": "通道占用",
}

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
setTimeout(() => { try { ws.close(); } catch (err) {} setTimeout(() => process.exit(0), 300); }, 15000);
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
            f"# TC-IT-03 执行报告（API + WS） {RUN_TS}",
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

    def envelopes(self):
        out = []
        for line in self.snapshot():
            if not line.startswith("MSG "):
                continue
            try:
                env = json.loads(line[4:])
            except Exception:
                continue
            if isinstance(env, dict):
                out.append(env)
        return out

    def wait_env(self, msg_type, check=None, timeout=6.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for env in self.envelopes():
                if env.get("type") != msg_type:
                    continue
                data = env.get("data") if isinstance(env.get("data"), dict) else {}
                if check is None or check(data):
                    return env
            time.sleep(0.05)
        return None

    def wait_ready(self, timeout=6.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if "READY" in self.snapshot():
                return True
            time.sleep(0.05)
        return False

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


def test_TC_IT_03_message_audience():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-IT-03.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    ws_admin = None
    ws_p = None
    ws_q = None
    disabled_p2_id = None
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)

        # ---- 登录 admin 与 post-lab（观察者）----
        resp_ad = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        body_ad = resp_ad.json() if resp_ad.content else {}
        token_ad = _get(body_ad, "data", "token")
        headers_ad = {"Authorization": f"Bearer {token_ad}"}
        resp_q = client.post("/auth/login", json={"username": OBSERVER_USERNAME, "password": "Post@123"})
        body_q = resp_q.json() if resp_q.content else {}
        token_q = _get(body_q, "data", "token")
        user_q = _get(body_q, "data", "user", default={}) or {}
        rec.note(
            "登录 admin 与 post-lab",
            f"- admin：HTTP {resp_ad.status_code} code={body_ad.get('code')}\n"
            f"- post-lab：HTTP {resp_q.status_code} code={body_q.get('code')} "
            f"user=`{json.dumps(user_q, ensure_ascii=False)}`",
        )
        if not rec.check(
            f"admin 与 post-lab 登录 HTTP 200 / code == 0 / post-lab 为岗位账号且 areaId == {OBSERVER_AREA_ID}",
            resp_ad.status_code == 200 and body_ad.get("code") == 0 and isinstance(token_ad, str) and token_ad
            and resp_q.status_code == 200 and body_q.get("code") == 0 and isinstance(token_q, str) and token_q
            and user_q.get("accountType") == "post" and user_q.get("areaId") == OBSERVER_AREA_ID,
            f"admin={resp_ad.status_code}/{body_ad.get('code')} post-lab={resp_q.status_code}/{body_q.get('code')} user={user_q}",
        ):
            return

        # ================= 阶段 A：task.assigned 只给承接账号 =================
        with conn.cursor() as cur:
            cur.execute(
                "SELECT e.id AS event_id, e.event_no, e.event_type, e.event_level, e.status, "
                "c.id AS camera_id, c.name AS camera_name, c.area_id AS camera_area_id, a.name AS area_name, "
                "u.id AS user_id, u.username, u.area_id AS user_area_id "
                "FROM event e "
                "JOIN camera c ON c.id = e.camera_id "
                "JOIN area a ON a.id = c.area_id AND a.enabled = 1 "
                "JOIN user u ON u.area_id = a.id AND u.account_type='post' AND u.status=1 AND u.deleted_at IS NULL "
                "WHERE e.status='pending_dispatch' AND c.area_id <> %s "
                "AND NOT EXISTS (SELECT 1 FROM disposal_task dt WHERE dt.event_id = e.id) "
                "ORDER BY e.id LIMIT 1",
                (OBSERVER_AREA_ID,),
            )
            e1 = cur.fetchone()
        rec.note("阶段 A 前置：选取待派发事件", f"- 结果：`{json.dumps(e1, ensure_ascii=False, default=str)}`")
        if not rec.check(
            "阶段 A 前置：存在无任务的 pending_dispatch 事件 E1，区域启用且有启用岗位账号 P 且区域 ≠ post-lab 区域",
            e1 is not None
            and e1["status"] == "pending_dispatch"
            and e1["username"] != OBSERVER_USERNAME
            and int(e1["camera_area_id"]) != OBSERVER_AREA_ID
            and int(e1["user_area_id"]) == int(e1["camera_area_id"]),
            f"e1={e1}",
        ):
            return
        e1_id = int(e1["event_id"])
        p_id = int(e1["user_id"])
        p_username = e1["username"]

        resp_p = client.post("/auth/login", json={"username": p_username, "password": "Post@123"})
        body_p = resp_p.json() if resp_p.content else {}
        token_p = _get(body_p, "data", "token")
        user_p = _get(body_p, "data", "user", default={}) or {}
        rec.check(
            f"阶段 A 前置：承接账号 P（{p_username}）登录 HTTP 200 / code == 0 / accountType=post 且 id == {p_id}",
            resp_p.status_code == 200 and body_p.get("code") == 0 and isinstance(token_p, str) and token_p
            and user_p.get("accountType") == "post" and user_p.get("id") == p_id,
            f"status={resp_p.status_code} body={resp_p.text[:500]}",
        )

        # 建立 3 条 WS 连接
        ws_admin = WsClient(token_ad)
        ws_p = WsClient(token_p)
        ws_q = WsClient(token_q)
        rec.check(
            "阶段 A：admin / P / post-lab 三条 WS 连接均就绪",
            ws_admin.wait_ready() and ws_p.wait_ready() and ws_q.wait_ready(),
            f"admin={ws_admin.snapshot()[:3]} p={ws_p.snapshot()[:3]} q={ws_q.snapshot()[:3]}",
        )

        assign_body = {"eventId": e1_id, "assigneeId": p_id}
        assign_resp = client.post("/tasks", json=assign_body, headers=headers_ad)
        assign_json = assign_resp.json() if assign_resp.content else {}
        assign_data = assign_json.get("data") or {}
        rec.note(
            "阶段 A 人工指派请求与响应",
            f"- 请求：`POST {BASE}/tasks` body=`{json.dumps(assign_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {assign_resp.status_code}\n```json\n{json.dumps(assign_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "阶段 A：人工指派 HTTP 200 / code == 0 / taskNo 匹配规则 / eventStatus=pending_accept / assigneeId=P.id",
            assign_resp.status_code == 200
            and assign_json.get("code") == 0
            and isinstance(assign_data.get("taskId"), int)
            and isinstance(assign_data.get("taskNo"), str)
            and bool(TASK_NO_RE.match(assign_data.get("taskNo")))
            and assign_data.get("eventId") == e1_id
            and assign_data.get("eventStatus") == "pending_accept"
            and assign_data.get("assigneeId") == p_id,
            f"status={assign_resp.status_code} body={assign_resp.text[:500]}",
        )
        task_id = assign_data.get("taskId")
        with conn.cursor() as cur:
            cur.execute("SELECT id, title, priority, deadline, status, assignee_id FROM disposal_task WHERE id=%s", (task_id,))
            task_row = cur.fetchone()

        # P 收到 task.assigned
        env_p_assigned = ws_p.wait_env(
            "task.assigned", lambda d: d.get("taskId") == task_id, timeout=6.0
        )
        rec.note("阶段 A：P 收到 task.assigned", f"- `{json.dumps(env_p_assigned, ensure_ascii=False)}`")
        ws_data = (env_p_assigned or {}).get("data") or {}
        rec.check(
            "阶段 A：P 收到 task.assigned（data 10 键，taskId/taskNo/eventId/eventNo/title/priority/deadline/status/statusLabel/assigneeId 正确）",
            env_p_assigned is not None
            and isinstance(ws_data, dict)
            and set(ws_data.keys())
            == {"taskId", "taskNo", "eventId", "eventNo", "title", "priority", "deadline", "status", "statusLabel", "assigneeId"}
            and ws_data.get("taskId") == task_id
            and ws_data.get("taskNo") == assign_data.get("taskNo")
            and ws_data.get("eventId") == e1_id
            and ws_data.get("eventNo") == e1["event_no"]
            and ws_data.get("title") == task_row["title"]
            and ws_data.get("priority") == task_row["priority"]
            and ws_data.get("deadline") == assign_data.get("deadline")
            and ws_data.get("status") == "pending_accept"
            and ws_data.get("statusLabel") == "待接收"
            and ws_data.get("assigneeId") == p_id,
            f"env={env_p_assigned} task_row={task_row} assign_data={assign_data}",
        )

        # P 收到 event.updated
        env_p_event = ws_p.wait_env("event.updated", lambda d: d.get("eventId") == e1_id, timeout=6.0)
        rec.check(
            "阶段 A：P 收到 event.updated（eventId=E1 / status=pending_accept / statusLabel=待接收）",
            env_p_event is not None
            and (env_p_event.get("data") or {}).get("eventId") == e1_id
            and (env_p_event.get("data") or {}).get("status") == "pending_accept"
            and (env_p_event.get("data") or {}).get("statusLabel") == "待接收",
            f"env={env_p_event}",
        )

        # admin 收到 event.updated，不收到 task.assigned
        env_ad_event = ws_admin.wait_env("event.updated", lambda d: d.get("eventId") == e1_id, timeout=6.0)
        rec.check(
            "阶段 A：admin 收到 event.updated（eventId=E1 / status=pending_accept）",
            env_ad_event is not None
            and (env_ad_event.get("data") or {}).get("eventId") == e1_id
            and (env_ad_event.get("data") or {}).get("status") == "pending_accept",
            f"env={env_ad_event}",
        )
        time.sleep(1.0)
        rec.check(
            "阶段 A：admin 不收到 task.assigned",
            not any(e.get("type") == "task.assigned" for e in ws_admin.envelopes()),
            f"admin_envs={[e.get('type') for e in ws_admin.envelopes()]}",
        )
        rec.check(
            "阶段 A：post-lab 不收到 task.assigned，也不收到 eventId=E1 的 event.updated（区域不越界）",
            not any(e.get("type") == "task.assigned" for e in ws_q.envelopes())
            and not any(
                e.get("type") == "event.updated" and (e.get("data") or {}).get("eventId") == e1_id
                for e in ws_q.envelopes()
            ),
            f"post-lab_envs={[(e.get('type'), (e.get('data') or {}).get('eventId')) for e in ws_q.envelopes()]}",
        )

        # 阶段 A 数据库断言
        with conn.cursor() as cur:
            cur.execute("SELECT status FROM event WHERE id=%s", (e1_id,))
            e1_after = cur.fetchone()
            cur.execute(
                "SELECT id, event_id, assignee_id, status FROM disposal_task WHERE event_id=%s ORDER BY id",
                (e1_id,),
            )
            e1_tasks = cur.fetchall()
        rec.note(
            "阶段 A 数据库状态",
            f"- 事件 {e1_id}：`{json.dumps(e1_after, ensure_ascii=False, default=str)}`\n"
            f"- 事件任务：`{json.dumps(e1_tasks, ensure_ascii=False, default=str)}`",
        )
        rec.check(
            "阶段 A 数据库：E1 status=pending_accept，该事件 disposal_task 行数为 1 且 assignee_id=P.id、status=pending_accept",
            e1_after is not None
            and e1_after["status"] == "pending_accept"
            and len(e1_tasks) == 1
            and int(e1_tasks[0]["assignee_id"]) == p_id
            and e1_tasks[0]["status"] == "pending_accept",
            f"event={e1_after} tasks={e1_tasks}",
        )

        # ================= 阶段 B：task.unassigned 只给 task:dispatch =================
        with conn.cursor() as cur:
            cur.execute(
                "SELECT e.id AS event_id, e.event_no, e.event_type, e.event_level, e.status, "
                "c.id AS camera_id, c.name AS camera_name, c.area_id AS camera_area_id, a.name AS area_name, "
                "u.id AS user_id, u.username, u.area_id AS user_area_id "
                "FROM event e "
                "JOIN camera c ON c.id = e.camera_id "
                "JOIN area a ON a.id = c.area_id AND a.enabled = 1 "
                "JOIN user u ON u.area_id = a.id AND u.account_type='post' AND u.status=1 AND u.deleted_at IS NULL "
                "WHERE e.status='pending' AND c.area_id <> %s "
                "AND NOT EXISTS (SELECT 1 FROM disposal_task dt WHERE dt.event_id = e.id) "
                "ORDER BY e.id LIMIT 1",
                (OBSERVER_AREA_ID,),
            )
            e2 = cur.fetchone()
        rec.note("阶段 B 前置：选取待复核事件", f"- 结果：`{json.dumps(e2, ensure_ascii=False, default=str)}`")
        if not rec.check(
            "阶段 B 前置：存在无任务的 pending 事件 E2，区域启用且有启用岗位账号 P2 且区域 ≠ post-lab 区域、P2 不是 P",
            e2 is not None
            and e2["status"] == "pending"
            and int(e2["camera_area_id"]) != OBSERVER_AREA_ID
            and int(e2["user_area_id"]) == int(e2["camera_area_id"])
            and int(e2["user_id"]) != p_id,
            f"e2={e2}",
        ):
            return
        e2_id = int(e2["event_id"])
        p2_id = int(e2["user_id"])
        p2_username = e2["username"]

        with conn.cursor() as cur:
            cur.execute("UPDATE user SET status=0 WHERE id=%s", (p2_id,))
            disable_rows = cur.rowcount
            cur.execute("SELECT id, username, status FROM user WHERE id=%s", (p2_id,))
            p2_after = cur.fetchone()
        disabled_p2_id = p2_id
        rec.note(
            "阶段 B 停用 P2",
            f"- P2={p2_username}（id={p2_id}），`UPDATE user SET status=0 WHERE id={p2_id}` 影响 {disable_rows} 行；当前 `{p2_after}`",
        )
        rec.check(
            "阶段 B 前置：P2 临时停用成功",
            disable_rows == 1 and p2_after is not None and int(p2_after["status"]) == 0,
            f"rows={disable_rows} row={p2_after}",
        )

        review_resp = client.post(f"/events/{e2_id}/review", json={"result": "valid"}, headers=headers_ad)
        review_json = review_resp.json() if review_resp.content else {}
        review_data = review_json.get("data") or {}
        rec.note(
            "阶段 B 复核有效请求与响应",
            f"- 请求：`POST {BASE}/events/{e2_id}/review` body=`{{\"result\":\"valid\"}}`\n"
            f"- 响应：HTTP {review_resp.status_code}\n```json\n{json.dumps(review_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "阶段 B：复核有效 HTTP 200 / code == 0 / data.status=pending_dispatch / dispatch.dispatched=false / dispatch.reason=no_post_account",
            review_resp.status_code == 200
            and review_json.get("code") == 0
            and review_data.get("status") == "pending_dispatch"
            and _get(review_data, "dispatch", "dispatched") is False
            and _get(review_data, "dispatch", "reason") == "no_post_account",
            f"status={review_resp.status_code} body={review_resp.text[:500]}",
        )

        env_ad_unassigned = ws_admin.wait_env("task.unassigned", lambda d: d.get("eventId") == e2_id, timeout=6.0)
        rec.note("阶段 B：admin 收到 task.unassigned", f"- `{json.dumps(env_ad_unassigned, ensure_ascii=False)}`")
        un_data = (env_ad_unassigned or {}).get("data") or {}
        rec.check(
            "阶段 B：admin 收到 task.unassigned（data 6 键 eventId/eventNo/eventType/eventLabel/cameraName/reason 正确）",
            env_ad_unassigned is not None
            and isinstance(un_data, dict)
            and set(un_data.keys()) == {"eventId", "eventNo", "eventType", "eventLabel", "cameraName", "reason"}
            and un_data.get("eventId") == e2_id
            and un_data.get("eventNo") == e2["event_no"]
            and un_data.get("eventType") == e2["event_type"]
            and un_data.get("eventLabel") == EVENT_LABELS.get(e2["event_type"], e2["event_type"])
            and un_data.get("cameraName") == e2["camera_name"]
            and un_data.get("reason") == "no_post_account",
            f"env={env_ad_unassigned} e2={e2}",
        )
        env_ad_event2 = ws_admin.wait_env("event.updated", lambda d: d.get("eventId") == e2_id, timeout=6.0)
        rec.check(
            "阶段 B：admin 收到 event.updated（eventId=E2 / status=pending_dispatch / statusLabel=待派发）",
            env_ad_event2 is not None
            and (env_ad_event2.get("data") or {}).get("eventId") == e2_id
            and (env_ad_event2.get("data") or {}).get("status") == "pending_dispatch"
            and (env_ad_event2.get("data") or {}).get("statusLabel") == "待派发",
            f"env={env_ad_event2}",
        )
        time.sleep(1.0)
        rec.check(
            "阶段 B：post-lab 不收到 task.unassigned，也不收到 eventId=E2 的 event.updated",
            not any(e.get("type") == "task.unassigned" for e in ws_q.envelopes())
            and not any(
                e.get("type") == "event.updated" and (e.get("data") or {}).get("eventId") == e2_id
                for e in ws_q.envelopes()
            ),
            f"post-lab_envs={[(e.get('type'), (e.get('data') or {}).get('eventId')) for e in ws_q.envelopes()]}",
        )
        rec.check(
            "阶段 B：P 不收到 task.unassigned",
            not any(e.get("type") == "task.unassigned" for e in ws_p.envelopes()),
            f"p_envs={[e.get('type') for e in ws_p.envelopes()]}",
        )

        # 恢复 P2
        with conn.cursor() as cur:
            cur.execute("UPDATE user SET status=1 WHERE id=%s", (p2_id,))
            cur.execute("SELECT id, status FROM user WHERE id=%s", (p2_id,))
            p2_restored = cur.fetchone()
        disabled_p2_id = None
        rec.check(
            "阶段 B 收尾：恢复 P2 status=1",
            p2_restored is not None and int(p2_restored["status"]) == 1,
            f"row={p2_restored}",
        )

        # 阶段 B 数据库断言
        with conn.cursor() as cur:
            cur.execute("SELECT status FROM event WHERE id=%s", (e2_id,))
            e2_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task WHERE event_id=%s", (e2_id,))
            e2_task_count = int(cur.fetchone()["c"])
        rec.note(
            "阶段 B 数据库状态",
            f"- 事件 {e2_id}：`{json.dumps(e2_after, ensure_ascii=False, default=str)}`，任务行数={e2_task_count}",
        )
        rec.check(
            "阶段 B 数据库：E2 status=pending_dispatch 且该事件 disposal_task 行数为 0",
            e2_after is not None and e2_after["status"] == "pending_dispatch" and e2_task_count == 0,
            f"event={e2_after} tasks={e2_task_count}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if disabled_p2_id is not None and conn is not None:
            try:
                with conn.cursor() as cur:
                    cur.execute("UPDATE user SET status=1 WHERE id=%s", (disabled_p2_id,))
            except Exception:
                pass
        for ws in (ws_admin, ws_p, ws_q):
            if ws is not None:
                ws.stop()
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-IT-03 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
