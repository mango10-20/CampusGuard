r"""TC-12-02 复查退回（API + WebSocket）：admin 对 pending_recheck 任务复查 return。

动态选取一条任务与事件均为 pending_recheck、承接账号为启用岗位账号 P 的任务 T
（单独运行基线命中任务 69/事件 179 post-dorm；run_all 命中 TC-11-06 产生的任务 68/
事件 178 post-lab），admin 提交 {"result":"return","note":"缺少现场照片，请补充"}：
任务与事件回 processing、finished_at 仍为空、新增 event_review(recheck/return)、
task_progress(return)、system_log(task.recheck)，WS 分别推 event.updated 与
task.assigned（P 收到整改提醒），时间线与详情进度显示「复查退回」。

断言来源：openspec/specs/task-dispatch/spec.md「复查 / 复查退回」Scenario、
openspec/specs/realtime-push/spec.md「事件消息推送」「任务派发消息推送」、
docs/04 §5/§6、docs/05 §2、tests/CASES.md TC-12-02。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-12-02.py -q
"""

from __future__ import annotations

import json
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
REPORT_PATH = REPORT_DIR / f"run_TC-12-02_{RUN_TS}.md"

REVIEWER_ID = 1
STAFF_ID = None  # admin 不绑定自然人，新发生复查的 staff_id 为 NULL
STAFF_NAME = None
NOTE = "缺少现场照片，请补充"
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
            f"# TC-12-02 执行报告（API + WS） {RUN_TS}",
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


def test_TC_12_02_recheck_return():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-12-02.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    ws_ad = None
    ws_p = None
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)

        # ---- 登录 admin ----
        resp_ad = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        body_ad = resp_ad.json() if resp_ad.content else {}
        token_ad = _get(body_ad, "data", "token")
        headers_ad = {"Authorization": f"Bearer {token_ad}"}
        rec.note(
            "登录 admin",
            f"- 响应：HTTP {resp_ad.status_code} code={body_ad.get('code')}",
        )
        if not rec.check(
            "admin 登录 HTTP 200 / code == 0 / token 非空（personal，staff_id=NULL，权限含 task:recheck）",
            resp_ad.status_code == 200
            and body_ad.get("code") == 0
            and isinstance(token_ad, str)
            and bool(token_ad),
            f"status={resp_ad.status_code} body={resp_ad.text[:500]}",
        ):
            return

        # ---- 前置：动态选取 pending_recheck 任务 + 事件 ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT t.id AS task_id, t.task_no, t.title, t.priority, t.deadline, t.assignee_id, "
                "t.handler_staff_id, t.finished_at, t.submitted_at, "
                "e.id AS event_id, e.event_no, e.event_type, e.event_level, e.status AS event_status, "
                "u.id AS user_id, u.username, u.account_type, u.area_id AS user_area_id, "
                "c.area_id AS camera_area_id, a.name AS area_name "
                "FROM disposal_task t JOIN event e ON e.id = t.event_id JOIN user u ON u.id = t.assignee_id "
                "LEFT JOIN camera c ON c.id = e.camera_id LEFT JOIN area a ON a.id = c.area_id "
                "WHERE t.status='pending_recheck' AND e.status='pending_recheck' "
                "AND u.account_type='post' AND u.status=1 AND u.deleted_at IS NULL "
                "ORDER BY t.id LIMIT 1"
            )
            target = cur.fetchone()
        rec.note(
            "前置：动态选取待复查任务",
            f"- 选取结果：`{json.dumps(target, ensure_ascii=False, default=str)}`",
        )
        if not rec.check(
            "前置：存在任务与事件均为 pending_recheck、承接账号为启用岗位账号 P 的任务",
            target is not None
            and target["event_status"] == "pending_recheck"
            and target["account_type"] == "post"
            and int(target["user_area_id"]) == int(target["camera_area_id"]),
            f"target={target}",
        ):
            return
        task_id = int(target["task_id"])
        event_id = int(target["event_id"])
        event_no = target["event_no"]
        event_type = target["event_type"]
        event_label = EVENT_LABELS.get(event_type, event_type)
        task_no = target["task_no"]
        task_title = target["title"]
        task_priority = target["priority"]
        assignee_id = int(target["assignee_id"])
        post_username = target["username"]

        # ---- 登录岗位账号 P ----
        resp_p = client.post("/auth/login", json={"username": post_username, "password": "Post@123"})
        body_p = resp_p.json() if resp_p.content else {}
        token_p = _get(body_p, "data", "token")
        user_p = _get(body_p, "data", "user", default={}) or {}
        headers_p = {"Authorization": f"Bearer {token_p}"}
        rec.note(
            f"登录岗位账号 P：{post_username}",
            f"- 响应：HTTP {resp_p.status_code} code={body_p.get('code')} "
            f"user=`{json.dumps(user_p, ensure_ascii=False)}`",
        )
        if not rec.check(
            f"{post_username} 登录 HTTP 200 / code == 0 / 为岗位账号且 user.id == {assignee_id}",
            resp_p.status_code == 200
            and body_p.get("code") == 0
            and isinstance(token_p, str)
            and bool(token_p)
            and user_p.get("accountType") == "post"
            and user_p.get("id") == assignee_id,
            f"status={resp_p.status_code} body={resp_p.text[:500]}",
        ):
            return

        # ---- 执行前基线 ----
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM task_progress WHERE task_id=%s", (task_id,))
            task_progress_before = int(cur.fetchone()["c"])
            cur.execute("SELECT COUNT(*) AS c FROM disposal_feedback WHERE task_id=%s", (task_id,))
            task_feedback_before = int(cur.fetchone()["c"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM event_review")
            rv_row = cur.fetchone()
            review_count_before, review_max_before = int(rv_row["c"]), int(rv_row["m"])
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task")
            task_count_before = int(cur.fetchone()["c"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM task_progress")
            tp_row = cur.fetchone()
            progress_count_before, progress_max_before = int(tp_row["c"]), int(tp_row["m"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
            log_row = cur.fetchone()
            log_count_before, log_max_before = int(log_row["c"]), int(log_row["m"])
        rec.note(
            "执行前基线",
            f"- 任务 {task_id}：progress={task_progress_before} feedback={task_feedback_before}\n"
            f"- 全局计数：review={review_count_before}/{review_max_before} task={task_count_before} "
            f"progress={progress_count_before}/{progress_max_before} log={log_count_before}/{log_max_before}",
        )

        # ---- 建立两条 WS 连接 ----
        ws_ad = WsClient(token_ad)
        ws_p = WsClient(token_p)
        ready_ad = ws_ad.wait_for(lambda line: line == "READY", timeout=6.0)
        ready_p = ws_p.wait_for(lambda line: line == "READY", timeout=6.0)
        rec.check(
            "WS：admin 与 P 分别连接 /ws 就绪（收到 READY）",
            ready_ad is not None and ready_p is not None,
            f"admin={ws_ad.snapshot()[:3]} p={ws_p.snapshot()[:3]}",
        )

        # ---- 提交复查退回 ----
        req_body = {"result": "return", "note": NOTE}
        resp = client.post(f"/tasks/{task_id}/recheck", json=req_body, headers=headers_ad)
        resp_json = resp.json() if resp.content else {}
        data = resp_json.get("data") or {}
        rec.note(
            "复查退回请求与响应",
            f"- 请求：`POST {BASE}/tasks/{task_id}/recheck` body=`{json.dumps(req_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp.status_code}\n```json\n{json.dumps(resp_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check("HTTP 200", resp.status_code == 200, f"status={resp.status_code} body={resp.text[:500]}")
        rec.check("code == 0 / message == ok", resp_json.get("code") == 0 and resp_json.get("message") == "ok",
                  f"code={resp_json.get('code')} message={resp_json.get('message')}")
        review_id = data.get("reviewId")
        rec.check(
            "data 恰好 5 键 taskId/status/eventStatus/result/reviewId",
            isinstance(resp_json.get("data"), dict)
            and set(data.keys()) == {"taskId", "status", "eventStatus", "result", "reviewId"},
            f"keys={sorted(data.keys()) if isinstance(data, dict) else data}",
        )
        rec.check(
            "data.taskId == T / status == processing / eventStatus == processing / result == return / reviewId 正整数",
            data.get("taskId") == task_id
            and data.get("status") == "processing"
            and data.get("eventStatus") == "processing"
            and data.get("result") == "return"
            and isinstance(review_id, int)
            and not isinstance(review_id, bool)
            and review_id > 0,
            f"data={data}",
        )

        # ---- WS：admin 收 event.updated；P 收 task.assigned ----
        line_ad = ws_ad.wait_for(lambda line: line.startswith("MSG ") and '"event.updated"' in line, timeout=6.0)
        rec.note("admin WS 收到消息", f"- 匹配行：`{line_ad}`\n- 全部行：`{json.dumps(ws_ad.snapshot(), ensure_ascii=False)}`")
        env_ad = None
        if line_ad:
            try:
                env_ad = json.loads(line_ad[4:])
            except Exception:
                env_ad = None
        ws_data_ad = (env_ad or {}).get("data") or {}
        rec.check(
            "admin WS 收到 event.updated 信封（ts 带时区），data 恰好 6 键且值正确",
            env_ad is not None
            and env_ad.get("type") == "event.updated"
            and isinstance(env_ad.get("ts"), str)
            and _parse_iso(env_ad.get("ts")) is not None
            and _parse_iso(env_ad.get("ts")).tzinfo is not None
            and isinstance(ws_data_ad, dict)
            and set(ws_data_ad.keys()) == {"eventId", "eventNo", "status", "statusLabel", "eventType", "eventLabel"}
            and ws_data_ad.get("eventId") == event_id
            and ws_data_ad.get("eventNo") == event_no
            and ws_data_ad.get("status") == "processing"
            and ws_data_ad.get("statusLabel") == "处理中"
            and ws_data_ad.get("eventType") == event_type
            and ws_data_ad.get("eventLabel") == event_label,
            f"env={env_ad}",
        )

        line_p = ws_p.wait_for(lambda line: line.startswith("MSG ") and '"task.assigned"' in line, timeout=6.0)
        rec.note("P WS 收到消息", f"- 匹配行：`{line_p}`\n- 全部行：`{json.dumps(ws_p.snapshot(), ensure_ascii=False)}`")
        env_p = None
        if line_p:
            try:
                env_p = json.loads(line_p[4:])
            except Exception:
                env_p = None
        ws_data_p = (env_p or {}).get("data") or {}

        # ---- 任务详情（先取，用于比对 task.assigned.deadline 与 feedbacks）----
        mk_resp = client.get(f"/tasks/{task_id}", headers=headers_ad)
        mk_json = mk_resp.json() if mk_resp.content else {}
        mk = mk_json.get("data") or {}
        progress = mk.get("progress") or []
        feedbacks = mk.get("feedbacks") or []
        rec.note("任务详情响应", f"- HTTP {mk_resp.status_code}\n```json\n{json.dumps(mk_json, ensure_ascii=False, indent=2)}\n```")

        rec.check(
            "P WS 收到 task.assigned 信封（ts 带时区），data 恰好 10 键且值为退回后的 processing/处理中",
            env_p is not None
            and env_p.get("type") == "task.assigned"
            and isinstance(env_p.get("ts"), str)
            and _parse_iso(env_p.get("ts")) is not None
            and _parse_iso(env_p.get("ts")).tzinfo is not None
            and isinstance(ws_data_p, dict)
            and set(ws_data_p.keys())
            == {"taskId", "taskNo", "eventId", "eventNo", "title", "priority", "deadline", "status", "statusLabel", "assigneeId"}
            and ws_data_p.get("taskId") == task_id
            and ws_data_p.get("taskNo") == task_no
            and ws_data_p.get("eventId") == event_id
            and ws_data_p.get("eventNo") == event_no
            and ws_data_p.get("title") == task_title
            and ws_data_p.get("priority") == task_priority
            and ws_data_p.get("deadline") == mk.get("deadline")
            and ws_data_p.get("status") == "processing"
            and ws_data_p.get("statusLabel") == "处理中"
            and ws_data_p.get("assigneeId") == assignee_id,
            f"env_p={env_p} detail_deadline={mk.get('deadline')}",
        )

        # ---- 事件详情与时间线 ----
        ev_resp = client.get(f"/events/{event_id}", headers=headers_ad)
        ev_json = ev_resp.json() if ev_resp.content else {}
        rec.note("事件详情响应", f"- HTTP {ev_resp.status_code}\n```json\n{json.dumps(ev_json, ensure_ascii=False, indent=2)}\n```")
        rec.check(
            f"GET /events/{event_id} 返回 status=processing / statusLabel=处理中",
            ev_resp.status_code == 200
            and _get(ev_json, "data", "status") == "processing"
            and _get(ev_json, "data", "statusLabel") == "处理中",
            f"status={ev_resp.status_code} data={ev_json.get('data')}",
        )
        tl_resp = client.get(f"/events/{event_id}/timeline", headers=headers_ad)
        tl_json = tl_resp.json() if tl_resp.content else {}
        tl_items = _get(tl_json, "data", "items", default=[]) or []
        tl_last = tl_items[-1] if tl_items else {}
        rec.note("事件时间线响应", f"- HTTP {tl_resp.status_code}\n```json\n{json.dumps(tl_json, ensure_ascii=False, indent=2)}\n```")
        rec.check(
            f"GET /events/{event_id}/timeline 末条为 review/复查退回/content 为复查意见",
            tl_resp.status_code == 200
            and tl_json.get("code") == 0
            and tl_last.get("type") == "review"
            and tl_last.get("title") == "复查退回"
            and tl_last.get("content") == NOTE
            and _parse_iso(tl_last.get("time")) is not None
            and _parse_iso(tl_last.get("time")).tzinfo is not None,
            f"items={tl_items}",
        )

        # ---- 任务详情断言 ----
        rec.check(
            f"GET /tasks/{task_id} HTTP 200 / code == 0 / status=processing / statusLabel=处理中 / finishedAt=null / event.eventStatus=processing",
            mk_resp.status_code == 200
            and mk_json.get("code") == 0
            and mk.get("status") == "processing"
            and mk.get("statusLabel") == "处理中"
            and mk.get("finishedAt") is None
            and _get(mk, "event", "eventStatus") == "processing"
            and _get(mk, "event", "eventStatusLabel") == "处理中",
            f"status={mk_resp.status_code} mk={ {k: mk.get(k) for k in ('status','statusLabel','finishedAt','event')} }",
        )
        last_progress = progress[-1] if progress else {}
        rec.check(
            "详情 progress 长度较执行前 +1，末条 return/复查退回/pending_recheck→processing/operatorId=1/operatorName=张伟/staffId=null/staffName=null/content 为复查意见",
            len(progress) == task_progress_before + 1
            and last_progress.get("action") == "return"
            and last_progress.get("actionLabel") == "复查退回"
            and last_progress.get("fromStatus") == "pending_recheck"
            and last_progress.get("fromStatusLabel") == "待复查"
            and last_progress.get("toStatus") == "processing"
            and last_progress.get("toStatusLabel") == "处理中"
            and last_progress.get("operatorId") == REVIEWER_ID
            and last_progress.get("operatorName") == "张伟"
            and last_progress.get("staffId") == STAFF_ID
            and last_progress.get("staffName") == STAFF_NAME
            and last_progress.get("content") == NOTE,
            f"before={task_progress_before} progress={progress}",
        )
        rec.check(
            "详情 feedbacks 长度不变",
            len(feedbacks) == task_feedback_before,
            f"before={task_feedback_before} after={len(feedbacks)} feedbacks={feedbacks}",
        )

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, status, finished_at, handler_staff_id FROM disposal_task WHERE id=%s",
                (task_id,),
            )
            task_after = cur.fetchone()
            cur.execute("SELECT id, status FROM event WHERE id=%s", (event_id,))
            event_after = cur.fetchone()
            cur.execute(
                "SELECT id, event_id, reviewer_id, staff_id, review_type, result, note, reviewed_at "
                "FROM event_review WHERE id=%s",
                (review_id,),
            )
            review_row = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM event_review")
            rv_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task")
            task_count_after = int(cur.fetchone()["c"])
            cur.execute(
                "SELECT id, task_id, operator_id, staff_id, action, from_status, to_status, content "
                "FROM task_progress WHERE id > %s ORDER BY id",
                (progress_max_before,),
            )
            progress_new = cur.fetchall()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM task_progress")
            tp_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
            log_after = cur.fetchone()
            cur.execute(
                "SELECT id, user_id, module, action, target_type, target_id, detail, success "
                "FROM system_log WHERE id > %s ORDER BY id",
                (log_max_before,),
            )
            log_new = cur.fetchall()
        rec.note(
            "数据库落库结果",
            f"- 任务 {task_id}：`{json.dumps(task_after, ensure_ascii=False, default=str)}`\n"
            f"- 事件 {event_id}：`{json.dumps(event_after, ensure_ascii=False, default=str)}`\n"
            f"- event_review 新行：`{json.dumps(review_row, ensure_ascii=False, default=str)}`\n"
            f"- task_progress 新行：`{json.dumps(progress_new, ensure_ascii=False, default=str)}`\n"
            f"- system_log 新行：`{json.dumps(log_new, ensure_ascii=False, default=str)}`\n"
            f"- 计数变化：review {review_count_before}/{review_max_before} → {rv_after}；"
            f"task {task_count_before} → {task_count_after}；"
            f"progress {progress_count_before}/{progress_max_before} → {tp_after}；"
            f"log {log_count_before}/{log_max_before} → {log_after}",
        )
        rec.check(
            "任务 T status == processing 且 finished_at IS NULL",
            task_after is not None and task_after["status"] == "processing" and task_after["finished_at"] is None,
            f"task_after={task_after}",
        )
        rec.check(
            "事件 E status == processing",
            event_after is not None and event_after["status"] == "processing",
            f"event_after={event_after}",
        )
        rec.check(
            "disposal_task 总数不变",
            task_count_after == task_count_before,
            f"before={task_count_before} after={task_count_after}",
        )
        rec.check(
            "event_review 总数 +1，新增行 id=reviewId 且 event_id=E/review_type=recheck/result=return/reviewer_id=1/staff_id=NULL/note 同请求/reviewed_at 非空",
            review_row is not None
            and int(review_row["id"]) == review_id
            and review_row["event_id"] == event_id
            and review_row["review_type"] == "recheck"
            and review_row["result"] == "return"
            and review_row["reviewer_id"] == REVIEWER_ID
            and review_row["staff_id"] == STAFF_ID
            and review_row["note"] == NOTE
            and review_row["reviewed_at"] is not None
            and int(rv_after["c"]) == review_count_before + 1
            and int(rv_after["m"]) == review_id,
            f"row={review_row} after={rv_after}",
        )
        new_progress = progress_new[-1] if progress_new else {}
        rec.check(
            "task_progress 总数 +1，新增行 task_id=T/action=return/operator_id=1/staff_id=NULL/pending_recheck→processing/content 同请求",
            len(progress_new) == 1
            and int(tp_after["c"]) == progress_count_before + 1
            and int(tp_after["m"]) == int(new_progress.get("id"))
            and int(tp_after["m"]) > progress_max_before
            and new_progress.get("task_id") == task_id
            and new_progress.get("action") == "return"
            and new_progress.get("operator_id") == REVIEWER_ID
            and new_progress.get("staff_id") == STAFF_ID
            and new_progress.get("from_status") == "pending_recheck"
            and new_progress.get("to_status") == "processing"
            and new_progress.get("content") == NOTE,
            f"new={progress_new} after={tp_after}",
        )
        new_log = log_new[-1] if log_new else {}
        detail_obj = _log_detail(new_log.get("detail")) if new_log else {}
        rec.check(
            "system_log 总数 +1，新增行 module=task/action=task.recheck/user_id=1/target_type=task/target_id=T/success=1，detail 含 result=return/fromStatus/toStatus/eventToStatus/reviewId",
            len(log_new) == 1
            and int(log_after["c"]) == log_count_before + 1
            and int(log_after["m"]) == int(new_log.get("id"))
            and int(log_after["m"]) > log_max_before
            and new_log.get("module") == "task"
            and new_log.get("action") == "task.recheck"
            and new_log.get("user_id") == REVIEWER_ID
            and new_log.get("target_type") == "task"
            and new_log.get("target_id") == str(task_id)
            and int(new_log.get("success")) == 1
            and detail_obj.get("result") == "return"
            and detail_obj.get("fromStatus") == "pending_recheck"
            and detail_obj.get("toStatus") == "processing"
            and detail_obj.get("eventToStatus") == "processing"
            and detail_obj.get("reviewId") == review_id,
            f"new_log={new_log} detail={detail_obj} after={log_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if ws_ad is not None:
            ws_ad.stop()
        if ws_p is not None:
            ws_p.stop()
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-12-02 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
