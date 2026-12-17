r"""TC-11-10 超时提醒（API + WS）：admin 与 post-lab 在线时把任务 68 的 deadline 改到过去，
等待扫描周期：两连接各收到且仅收到一次 task.timeout（同任务同 deadline 不重复），
列表/详情 overdue=true，任务/事件状态与 deadline 不被扫描修改、不写 system_log；收尾恢复原 deadline。

断言来源：openspec/specs/realtime-push/spec.md「任务超时扫描与推送容错」、
openspec/specs/task-dispatch/spec.md「任务列表查询」、docs/course/测试用例表.md TC-11-10、tests/CASES.md TC-11-10。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-11-10.py -q
"""

from __future__ import annotations

import json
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
REPORT_DIR = ROOT / "tests" / "reports"
RUN_TS = datetime.now().strftime("%Y%m%d_%H%M%S")
REPORT_PATH = REPORT_DIR / f"run_TC-11-10_{RUN_TS}.md"

NODE_WS_SCRIPT = r"""
const token = process.argv[1];
const ws = new WebSocket('ws://127.0.0.1:8000/ws?token=' + encodeURIComponent(token));
function out(line) { process.stdout.write(line + '\n'); }
ws.addEventListener('open', () => out('READY'));
ws.addEventListener('message', (e) => out('MSG ' + String(e.data)));
ws.addEventListener('close', (e) => { out('CLOSED ' + e.code); process.exit(0); });
ws.addEventListener('error', () => out('ERROR'));
process.stdin.on('data', (d) => {
  if (String(d).includes('stop')) {
    try { ws.close(); } catch (err) {}
    setTimeout(() => process.exit(0), 200);
  }
});
setTimeout(() => { try { ws.close(); } catch (err) {} setTimeout(() => process.exit(0), 200); }, 35000);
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
            f"# TC-11-10 执行报告（API + WS） {RUN_TS}",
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


class WsClient:
    def __init__(self, name, token):
        self.name = name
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
            if line.startswith("MSG "):
                try:
                    obj = json.loads(line[4:])
                except Exception:
                    continue
                if isinstance(obj, dict):
                    out.append(obj)
        return out

    def timeouts(self, task_id):
        return [e for e in self.envelopes() if e.get("type") == "task.timeout" and (e.get("data") or {}).get("taskId") == task_id]

    def wait_for(self, predicate, timeout=8.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for line in self.snapshot():
                if predicate(line):
                    return line
            time.sleep(0.05)
        return None

    def stop(self):
        try:
            self.proc.wait(timeout=0.2)
            return
        except Exception:
            pass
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


def test_TC_11_10_timeout_reminder():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D://software//Anaconda3//envs//cg-api//python.exe -m pytest tests//api//test_TC-11-10.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    admin_ws = assignee_ws = None
    original_deadline = None
    deadline_changed = False
    task_id = 0
    try:
        scan_sec = _scan_seconds()
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        # 动态选取 processing 任务：承接岗位账号与事件摄像头同区域、事件 processing。
        # 单独运行命中任务 68/事件 178/post-lab；run_all 顺序中 68 已被 TC-11-06 置为 pending_recheck，
        # 则命中前序遗留的 processing 任务（任务 135/事件 176/post-gate）。
        with conn.cursor() as cur:
            cur.execute(
                "SELECT t.id AS task_id, t.task_no, t.event_id, t.assignee_id, t.status, t.handler_staff_id, "
                "t.deadline, t.accepted_at, e.status AS event_status, e.camera_id, cam.area_id AS camera_area_id, "
                "u.id AS user_id, u.username "
                "FROM disposal_task t JOIN event e ON e.id=t.event_id JOIN camera cam ON cam.id=e.camera_id "
                "JOIN user u ON u.id=t.assignee_id "
                "WHERE t.status='processing' AND e.status='processing' "
                "AND u.account_type='post' AND u.status=1 AND u.deleted_at IS NULL AND u.area_id=cam.area_id "
                "ORDER BY t.id LIMIT 1"
            )
            task_before = cur.fetchone()
            if task_before is None:
                rec.check("前置：存在可测试的 processing 任务（承接岗位账号与事件摄像头同区域）", False, "无候选任务")
                return
            task_id = int(task_before["task_id"])
            event_id = int(task_before["event_id"])
            assignee_id = int(task_before["assignee_id"])
            assignee_username = task_before["username"]
            original_deadline = task_before["deadline"]
            cur.execute("SELECT id, status FROM event WHERE id=%s", (event_id,))
            event_before = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
            log_before = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM task_progress")
            prog_before = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM event_review")
            rev_before = cur.fetchone()

        admin_login = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        admin_json = admin_login.json() if admin_login.content else {}
        admin_token = (admin_json.get("data") or {}).get("token") or ""
        admin_headers = {"Authorization": f"Bearer {admin_token}"}
        assignee_login = client.post("/auth/login", json={"username": assignee_username, "password": "Post@123"})
        assignee_json = assignee_login.json() if assignee_login.content else {}
        assignee_token = (assignee_json.get("data") or {}).get("token") or ""
        rec.note(
            "前置：动态选取任务与登录、基线",
            f"- 任务：`{json.dumps(task_before, ensure_ascii=False, default=str)}`\n"
            f"- 事件 {event_id}：{event_before}\n"
            f"- admin HTTP {admin_login.status_code} / code={admin_json.get('code')}；{assignee_username} HTTP {assignee_login.status_code} / code={assignee_json.get('code')}\n"
            f"- 原 deadline：{original_deadline}；system_log {log_before}；task_progress {prog_before}；event_review {rev_before}；扫描周期={scan_sec}s",
        )
        rec.check(
            f"前置：admin 与 {assignee_username} 登录成功；任务 {task_id} processing（assignee_id={assignee_id} / event {event_id} processing）",
            admin_login.status_code == 200 and admin_json.get("code") == 0 and bool(admin_token)
            and assignee_login.status_code == 200 and assignee_json.get("code") == 0 and bool(assignee_token)
            and task_before["status"] == "processing" and task_before["assignee_id"] == assignee_id
            and task_before["event_id"] == event_id and event_before["status"] == "processing",
            f"admin={admin_login.status_code} assignee={assignee_login.status_code} task={task_before} event={event_before}",
        )

        # 先建立两条 WS 连接，等待 READY
        admin_ws = WsClient("admin", admin_token)
        assignee_ws = WsClient(assignee_username, assignee_token)
        for ws_client in (admin_ws, assignee_ws):
            ready = ws_client.wait_for(lambda ln: ln == "READY", timeout=8.0)
            rec.check(
                f"前置：{ws_client.name} WebSocket 连接建立（READY）",
                ready == "READY",
                f"lines={ws_client.snapshot()[:5]}",
            )
        time.sleep(0.3)

        # 将任务 deadline 改为当前时间前 3 分钟（每次运行唯一新值）
        new_dt = (datetime.now() - timedelta(minutes=3)).replace(microsecond=0)
        new_deadline = new_dt.strftime("%Y-%m-%d %H:%M:%S")
        new_deadline_iso = new_dt.strftime("%Y-%m-%dT%H:%M:%S") + "+08:00"
        with conn.cursor() as cur:
            cur.execute("UPDATE disposal_task SET deadline=%s WHERE id=%s", (new_deadline, task_id))
            cur.execute("SELECT deadline, status FROM disposal_task WHERE id=%s", (task_id,))
            row_changed = cur.fetchone()
        deadline_changed = True
        rec.note(
            "设置过期 deadline",
            f"- UPDATE disposal_task SET deadline={new_deadline} WHERE id={task_id}；DB 读取：{row_changed}\n"
            f"- 预期 ISO：{new_deadline_iso}",
        )
        rec.check(
            f"设置任务 {task_id} deadline 为过去时间成功且 status 仍 processing",
            row_changed["deadline"] is not None
            and row_changed["deadline"].strftime("%Y-%m-%d %H:%M:%S") == new_deadline
            and row_changed["status"] == "processing",
            f"row={row_changed}",
        )

        # 等待两端各收到一次 task.timeout
        wait_budget = max(12.0, scan_sec * 2 + 4)
        deadline_at = time.monotonic() + wait_budget
        while time.monotonic() < deadline_at:
            if admin_ws.timeouts(task_id) and assignee_ws.timeouts(task_id):
                break
            time.sleep(0.2)
        got_admin = admin_ws.timeouts(task_id)
        got_assignee = assignee_ws.timeouts(task_id)
        rec.note(
            "首次扫描收到的 task.timeout",
            f"- admin 收到 {len(got_admin)} 条：{got_admin}\n- {assignee_username} 收到 {len(got_assignee)} 条：{got_assignee}",
        )
        rec.check(
            f"① admin 收到 1 条 task.timeout（taskId={task_id}）",
            len(got_admin) == 1,
            f"got_admin={got_admin}",
        )
        rec.check(
            f"① {assignee_username} 收到 1 条 task.timeout（taskId={task_id}）",
            len(got_assignee) == 1,
            f"got_assignee={got_assignee}",
        )

        # 等待两个以上扫描周期，确认不再重复推送
        time.sleep(scan_sec * 2 + 2)
        admin_final = admin_ws.timeouts(task_id)
        assignee_final = assignee_ws.timeouts(task_id)
        rec.note(
            "等待两个扫描周期后",
            f"- admin task.timeout({task_id}) 共 {len(admin_final)} 条；{assignee_username} 共 {len(assignee_final)} 条",
        )
        rec.check(
            f"① 等待两个以上扫描周期后两连接 task.timeout({task_id}) 仍各恰 1 条（同任务同 deadline 只推一次）",
            len(admin_final) == 1 and len(assignee_final) == 1,
            f"admin={len(admin_final)} assignee={len(assignee_final)}",
        )

        msg = (admin_final or [None])[0]
        data = (msg or {}).get("data") or {}
        rec.note("task.timeout 消息内容", f"`{json.dumps(msg, ensure_ascii=False)}`")
        rec.check(
            f"① task.timeout 信封与 data 字段：type=task.timeout / taskId={task_id} / taskNo={task_before['task_no']} / eventId={event_id} / status=processing / statusLabel=处理中 / assigneeId={assignee_id} / deadline=所设过去时间 ISO",
            isinstance(msg, dict)
            and msg.get("type") == "task.timeout"
            and data.get("taskId") == task_id
            and data.get("taskNo") == task_before["task_no"]
            and data.get("eventId") == event_id
            and data.get("status") == "processing"
            and data.get("statusLabel") == "处理中"
            and data.get("assigneeId") == assignee_id
            and data.get("deadline") == new_deadline_iso,
            f"msg={msg}",
        )
        # 信封 ts 带时区
        ts = (msg or {}).get("ts")
        rec.check(
            "① 消息信封 ts 为带时区 ISO 字符串",
            isinstance(ts, str) and ("+" in ts or ts.endswith("Z")),
            f"ts={ts}",
        )

        # ② 列表 overdue
        r_list = client.get("/tasks", params={"status": "processing"}, headers=admin_headers)
        j_list = r_list.json() if r_list.content else {}
        items_list = (j_list.get("data") or {}).get("items") or []
        item_target = next((it for it in items_list if it.get("id") == task_id), None)
        rec.note(
            "② GET /tasks?status=processing",
            f"- HTTP {r_list.status_code} / code={j_list.get('code')} / total={(j_list.get('data') or {}).get('total')} / task{item_target is not None and task_id}={item_target}",
        )
        rec.check(
            f"② 列表 HTTP 200 / code=0 且任务 {task_id} overdue=true",
            r_list.status_code == 200 and j_list.get("code") == 0 and item_target is not None and item_target.get("overdue") is True,
            f"status={r_list.status_code} item={item_target}",
        )

        # ③ 详情 overdue
        r_detail = client.get(f"/tasks/{task_id}", headers=admin_headers)
        j_detail = r_detail.json() if r_detail.content else {}
        d_detail = j_detail.get("data") or {}
        rec.note(
            f"③ GET /tasks/{task_id}",
            f"- HTTP {r_detail.status_code} / code={j_detail.get('code')} / overdue={d_detail.get('overdue')} / status={d_detail.get('status')} / statusLabel={d_detail.get('statusLabel')} / deadline={d_detail.get('deadline')}",
        )
        rec.check(
            "③ 详情 HTTP 200 / code=0 / overdue=true / status=processing / statusLabel=处理中 / deadline 等于所设时间",
            r_detail.status_code == 200
            and j_detail.get("code") == 0
            and d_detail.get("overdue") is True
            and d_detail.get("status") == "processing"
            and d_detail.get("statusLabel") == "处理中"
            and d_detail.get("deadline") == new_deadline_iso,
            f"status={r_detail.status_code} body={r_detail.text[:400]}",
        )

        # ---- DB 断言：扫描只读 ----
        with conn.cursor() as cur:
            cur.execute("SELECT id, status, deadline, accepted_at, handler_staff_id FROM disposal_task WHERE id=%s", (task_id,))
            task_after = cur.fetchone()
            cur.execute("SELECT id, status FROM event WHERE id=%s", (event_id,))
            event_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
            log_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM task_progress")
            prog_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM event_review")
            rev_after = cur.fetchone()
        rec.note(
            "数据库：扫描前后",
            f"- 任务 {task_id}：{task_after}\n- 事件 {event_id}：{event_after}\n"
            f"- system_log {log_before} -> {log_after}；task_progress {prog_before} -> {prog_after}；event_review {rev_before} -> {rev_after}",
        )
        rec.check(
            f"DB：扫描不修改任务 {task_id} 状态与 deadline（仍 processing、deadline=所设过去时间）、事件 {event_id} 仍 processing",
            task_after["status"] == "processing"
            and task_after["deadline"].strftime("%Y-%m-%d %H:%M:%S") == new_deadline
            and task_after["handler_staff_id"] == task_before["handler_staff_id"]
            and event_after["status"] == "processing",
            f"task={task_after} event={event_after}",
        )
        rec.check(
            "DB：system_log/task_progress/event_review 总数与最大 id 不变（超时扫描不写库）",
            log_after == log_before and prog_after == prog_before and rev_after == rev_before,
            f"log {log_before}->{log_after} prog {prog_before}->{prog_after} rev {rev_before}->{rev_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        for ws_client in (admin_ws, assignee_ws):
            if ws_client is not None:
                ws_client.stop()
        if conn is not None:
            try:
                if deadline_changed and original_deadline is not None and task_id:
                    with conn.cursor() as cur:
                        cur.execute(
                            "UPDATE disposal_task SET deadline=%s WHERE id=%s",
                            (original_deadline.strftime("%Y-%m-%d %H:%M:%S"), task_id),
                        )
                        cur.execute("SELECT deadline, status FROM disposal_task WHERE id=%s", (task_id,))
                        restored = cur.fetchone()
                    rec.check(
                        f"收尾：恢复任务 {task_id} 原 deadline 且状态仍 processing",
                        restored["deadline"].strftime("%Y-%m-%d %H:%M:%S")
                        == original_deadline.strftime("%Y-%m-%d %H:%M:%S")
                        and restored["status"] == "processing",
                        f"restored={restored} original={original_deadline}",
                    )
            except Exception:
                pass
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-11-10(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
