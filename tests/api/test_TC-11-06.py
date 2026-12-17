r"""TC-11-06 提交反馈（API + WebSocket）：post-lab 对 processing 任务 68 提交反馈。

校验 POST /api/v1/tasks/68/feedback 写 disposal_feedback、任务与事件转 pending_recheck、
submitted_at 落库、task_progress(submit)、system_log(task.feedback)，WS 推 event.updated，
事件详情/时间线与任务详情反馈记录一致。

断言来源：openspec/specs/task-dispatch/spec.md「提交处置反馈 / 岗位账号提交反馈成功」、
openspec/specs/realtime-push/spec.md「事件消息推送」、docs/04 §5/§6、docs/05 §2、
tests/CASES.md TC-11-06。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-11-06.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-11-06_{RUN_TS}.md"

TASK_ID = 68
EVENT_ID = 178
EVENT_NO = "AL-20261216-9102"
OPERATOR_ID = 3
OPERATOR_NAME = "实验楼保安亭"
STAFF_ID = 2
STAFF_NAME = "陈明"
CONTENT = "现场为实验仪器蒸汽，非真实烟雾，已提醒操作规范"
RESULT = "已现场处置"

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
            f"# TC-11-06 执行报告（API + WS） {RUN_TS}",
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


def _parse_messages(lines):
    by_type = {}
    for line in lines:
        if not line.startswith("MSG "):
            continue
        try:
            env = json.loads(line[4:])
        except Exception:
            continue
        by_type.setdefault(env.get("type"), []).append(env)
    return by_type


def test_TC_11_06_submit_feedback():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-11-06.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    ws = None
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)

        # ---- 登录 post-lab ----
        resp_pl = client.post("/auth/login", json={"username": "post-lab", "password": "Post@123"})
        body_pl = resp_pl.json() if resp_pl.content else {}
        token_pl = _get(body_pl, "data", "token")
        user_pl = _get(body_pl, "data", "user", default={}) or {}
        headers_pl = {"Authorization": f"Bearer {token_pl}"}
        rec.note(
            "登录 post-lab",
            f"- 响应：HTTP {resp_pl.status_code} code={body_pl.get('code')} "
            f"user=`{json.dumps(user_pl, ensure_ascii=False)}`",
        )
        if not rec.check(
            "post-lab 登录 HTTP 200 / code == 0 / token 非空（post、areaId=2）",
            resp_pl.status_code == 200
            and body_pl.get("code") == 0
            and isinstance(token_pl, str)
            and bool(token_pl)
            and user_pl.get("accountType") == "post"
            and user_pl.get("areaId") == 2,
            f"status={resp_pl.status_code} body={resp_pl.text[:500]}",
        ):
            return

        # ---- 前置：任务 68 / 事件 178 / 人员 ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, task_no, event_id, status, assignee_id, handler_staff_id, accepted_at, started_at, "
                "submitted_at, finished_at FROM disposal_task WHERE id=%s",
                (TASK_ID,),
            )
            task_before = cur.fetchone()
            cur.execute("SELECT id, event_no, event_type, event_level, status, camera_id FROM event WHERE id=%s", (EVENT_ID,))
            event_before = cur.fetchone()
            cur.execute("SELECT id, name, area_id, enabled FROM staff WHERE id=%s", (STAFF_ID,))
            staff_row = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM disposal_feedback WHERE task_id=%s", (TASK_ID,))
            task_feedback_before = int(cur.fetchone()["c"])
            cur.execute("SELECT COUNT(*) AS c FROM task_progress WHERE task_id=%s", (TASK_ID,))
            task_progress_before = int(cur.fetchone()["c"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM disposal_feedback")
            fb_row = cur.fetchone()
            feedback_count_before, feedback_max_before = int(fb_row["c"]), int(fb_row["m"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM task_progress")
            tp_row = cur.fetchone()
            progress_count_before, progress_max_before = int(tp_row["c"]), int(tp_row["m"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
            log_row = cur.fetchone()
            log_count_before, log_max_before = int(log_row["c"]), int(log_row["m"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM event_review")
            rv_row = cur.fetchone()
            review_count_before, review_max_before = int(rv_row["c"]), int(rv_row["m"])
        rec.note(
            "前置：任务 68、事件 178 与人员基线",
            f"- 任务 68：`{json.dumps(task_before, ensure_ascii=False, default=str)}`\n"
            f"- 事件 178：`{json.dumps(event_before, ensure_ascii=False, default=str)}`\n"
            f"- 值班人员（staff {STAFF_ID}）：`{json.dumps(staff_row, ensure_ascii=False, default=str)}`\n"
            f"- 任务 68：progress={task_progress_before} feedback={task_feedback_before}\n"
            f"- 全局计数：feedback={feedback_count_before}/{feedback_max_before} "
            f"progress={progress_count_before}/{progress_max_before} "
            f"log={log_count_before}/{log_max_before} review={review_count_before}/{review_max_before}",
        )
        if not rec.check(
            "前置：任务 68 为 processing、assignee_id=3、handler_staff_id=2、submitted_at/finished_at 为 NULL；事件 178 为 processing",
            task_before is not None
            and task_before["status"] == "processing"
            and int(task_before["assignee_id"]) == OPERATOR_ID
            and int(task_before["handler_staff_id"]) == STAFF_ID
            and task_before["submitted_at"] is None
            and task_before["finished_at"] is None
            and event_before is not None
            and event_before["status"] == "processing"
            and event_before["event_no"] == EVENT_NO,
            f"task={task_before} event={event_before}",
        ):
            return
        rec.check(
            "前置：值守人陈明（staff id=2）属于区域 2 且启用、任务 68 尚无反馈记录",
            staff_row is not None
            and int(staff_row["area_id"]) == 2
            and int(staff_row["enabled"]) == 1
            and task_feedback_before == 0
            and task_progress_before == 3,
            f"staff={staff_row} feedback={task_feedback_before} progress={task_progress_before}",
        )

        # ---- 建立 WS 连接 ----
        ws = WsClient(token_pl)
        ready = ws.wait_for(lambda line: line == "READY", timeout=6.0)
        rec.check("WS：post-lab 连接 /ws 就绪（收到 READY）", ready is not None, f"lines={ws.snapshot()[:5]}")

        # ---- 提交反馈 ----
        req_body = {"staffId": STAFF_ID, "content": CONTENT, "result": RESULT}
        resp = client.post(f"/tasks/{TASK_ID}/feedback", json=req_body, headers=headers_pl)
        resp_json = resp.json() if resp.content else {}
        data = resp_json.get("data") or {}
        rec.note(
            "提交反馈请求与响应",
            f"- 请求：`POST {BASE}/tasks/{TASK_ID}/feedback` body=`{json.dumps(req_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp.status_code}\n```json\n{json.dumps(resp_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check("HTTP 200", resp.status_code == 200, f"status={resp.status_code} body={resp.text[:500]}")
        rec.check("code == 0 / message == ok", resp_json.get("code") == 0 and resp_json.get("message") == "ok",
                  f"code={resp_json.get('code')} message={resp_json.get('message')}")
        rec.check(
            "data 恰好 5 键 feedbackId/taskId/status/eventStatus/submittedAt",
            isinstance(resp_json.get("data"), dict)
            and set(data.keys()) == {"feedbackId", "taskId", "status", "eventStatus", "submittedAt"},
            f"keys={sorted(data.keys()) if isinstance(data, dict) else data}",
        )
        feedback_id = data.get("feedbackId")
        submitted_resp = _parse_iso(data.get("submittedAt"))
        rec.check(
            "data.feedbackId 正整数 / taskId == 68 / status == pending_recheck / eventStatus == pending_recheck",
            isinstance(feedback_id, int)
            and not isinstance(feedback_id, bool)
            and feedback_id > 0
            and data.get("taskId") == TASK_ID
            and data.get("status") == "pending_recheck"
            and data.get("eventStatus") == "pending_recheck",
            f"data={data}",
        )
        rec.check(
            "data.submittedAt 带 +08:00 且落在请求时刻 ±10 秒内",
            submitted_resp is not None
            and submitted_resp.tzinfo is not None
            and "+08:00" in str(data.get("submittedAt"))
            and abs((datetime.now(submitted_resp.tzinfo) - submitted_resp).total_seconds()) <= 10,
            f"submittedAt={data.get('submittedAt')}",
        )

        # ---- WS event.updated ----
        ws_line = ws.wait_for(lambda line: line.startswith("MSG ") and '"event.updated"' in line, timeout=6.0)
        rec.note("WS 收到消息", f"- 匹配行：`{ws_line}`\n- 全部行：`{json.dumps(ws.snapshot(), ensure_ascii=False)}`")
        env = None
        if ws_line:
            try:
                env = json.loads(ws_line[4:])
            except Exception:
                env = None
        ws_data = (env or {}).get("data") or {}
        rec.check(
            "WS 收到 event.updated 信封（含 type/data/ts，ts 带时区）",
            env is not None
            and env.get("type") == "event.updated"
            and isinstance(env.get("ts"), str)
            and _parse_iso(env.get("ts")) is not None
            and _parse_iso(env.get("ts")).tzinfo is not None,
            f"env={env}",
        )
        rec.check(
            "WS event.updated data 恰好 6 键且值正确",
            isinstance(env, dict)
            and isinstance(ws_data, dict)
            and set(ws_data.keys()) == {"eventId", "eventNo", "status", "statusLabel", "eventType", "eventLabel"}
            and ws_data.get("eventId") == EVENT_ID
            and ws_data.get("eventNo") == EVENT_NO
            and ws_data.get("status") == "pending_recheck"
            and ws_data.get("statusLabel") == "待复查"
            and ws_data.get("eventType") == "smoke"
            and ws_data.get("eventLabel") == "烟雾",
            f"ws_data={ws_data}",
        )

        # ---- 事件详情与时间线 ----
        ev_resp = client.get(f"/events/{EVENT_ID}", headers=headers_pl)
        ev_json = ev_resp.json() if ev_resp.content else {}
        rec.note("事件详情响应", f"- HTTP {ev_resp.status_code}\n```json\n{json.dumps(ev_json, ensure_ascii=False, indent=2)}\n```")
        rec.check(
            "GET /events/178 返回 status=pending_recheck / statusLabel=待复查",
            ev_resp.status_code == 200
            and _get(ev_json, "data", "status") == "pending_recheck"
            and _get(ev_json, "data", "statusLabel") == "待复查",
            f"status={ev_resp.status_code} data={ev_json.get('data')}",
        )
        tl_resp = client.get(f"/events/{EVENT_ID}/timeline", headers=headers_pl)
        tl_json = tl_resp.json() if tl_resp.content else {}
        tl_items = _get(tl_json, "data", "items", default=[]) or []
        tl_last = tl_items[-1] if tl_items else {}
        rec.note("事件时间线响应", f"- HTTP {tl_resp.status_code}\n```json\n{json.dumps(tl_json, ensure_ascii=False, indent=2)}\n```")
        rec.check(
            "GET /events/178/timeline 末条为 feedback/提交处置反馈/content 同请求",
            tl_resp.status_code == 200
            and tl_json.get("code") == 0
            and tl_last.get("type") == "feedback"
            and tl_last.get("title") == "提交处置反馈"
            and tl_last.get("content") == CONTENT
            and _parse_iso(tl_last.get("time")) is not None
            and _parse_iso(tl_last.get("time")).tzinfo is not None,
            f"items={tl_items}",
        )

        # ---- 任务详情 ----
        mk_resp = client.get(f"/tasks/{TASK_ID}", headers=headers_pl)
        mk_json = mk_resp.json() if mk_resp.content else {}
        mk = mk_json.get("data") or {}
        progress = mk.get("progress") or []
        feedbacks = mk.get("feedbacks") or []
        rec.note("任务详情响应", f"- HTTP {mk_resp.status_code}\n```json\n{json.dumps(mk_json, ensure_ascii=False, indent=2)}\n```")
        rec.check(
            "GET /tasks/68 HTTP 200 / code == 0 / status=pending_recheck / statusLabel=待复查 / finishedAt=null / event.eventStatus=pending_recheck",
            mk_resp.status_code == 200
            and mk_json.get("code") == 0
            and mk.get("status") == "pending_recheck"
            and mk.get("statusLabel") == "待复查"
            and mk.get("finishedAt") is None
            and _get(mk, "event", "eventStatus") == "pending_recheck"
            and _get(mk, "event", "eventStatusLabel") == "待复查",
            f"status={mk_resp.status_code} mk={ {k: mk.get(k) for k in ('status','statusLabel','finishedAt','event')} }",
        )
        mk_submitted = _parse_iso(mk.get("submittedAt"))
        rec.check(
            "详情 submittedAt 非空且与响应 submittedAt 相差 < 2 秒",
            mk_submitted is not None and submitted_resp is not None
            and abs((mk_submitted - submitted_resp).total_seconds()) < 2,
            f"detail={mk.get('submittedAt')} resp={data.get('submittedAt')}",
        )
        last_progress = progress[-1] if progress else {}
        rec.check(
            "详情 progress 长度 4，末条 submit/提交反馈/processing→pending_recheck/operatorId=3/operatorName=实验楼保安亭/staffId=2/staffName=陈明/content=提交处置反馈",
            len(progress) == 4
            and last_progress.get("action") == "submit"
            and last_progress.get("actionLabel") == "提交反馈"
            and last_progress.get("fromStatus") == "processing"
            and last_progress.get("fromStatusLabel") == "处理中"
            and last_progress.get("toStatus") == "pending_recheck"
            and last_progress.get("toStatusLabel") == "待复查"
            and last_progress.get("operatorId") == OPERATOR_ID
            and last_progress.get("operatorName") == OPERATOR_NAME
            and last_progress.get("staffId") == STAFF_ID
            and last_progress.get("staffName") == STAFF_NAME
            and last_progress.get("content") == "提交处置反馈",
            f"progress={progress}",
        )
        fb_item = feedbacks[0] if len(feedbacks) == 1 else {}
        rec.check(
            "详情 feedbacks 长度 1 且字段与请求一致（id=feedbackId/submitterId=3/submitterName=实验楼保安亭/staffId=2/staffName=陈明/mediaPaths=[]）",
            len(feedbacks) == 1
            and fb_item.get("id") == feedback_id
            and fb_item.get("submitterId") == OPERATOR_ID
            and fb_item.get("submitterName") == OPERATOR_NAME
            and fb_item.get("staffId") == STAFF_ID
            and fb_item.get("staffName") == STAFF_NAME
            and fb_item.get("content") == CONTENT
            and fb_item.get("result") == RESULT
            and fb_item.get("mediaPaths") == [],
            f"feedbacks={feedbacks}",
        )

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, task_id, submitter_id, staff_id, content, result, media_paths, created_at "
                "FROM disposal_feedback WHERE id=%s",
                (feedback_id,),
            )
            fb_row_after = cur.fetchone()
            cur.execute(
                "SELECT id, status, submitted_at, finished_at, handler_staff_id FROM disposal_task WHERE id=%s",
                (TASK_ID,),
            )
            task_after = cur.fetchone()
            cur.execute("SELECT id, status FROM event WHERE id=%s", (EVENT_ID,))
            event_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM disposal_feedback")
            fb_after = cur.fetchone()
            cur.execute(
                "SELECT id, task_id, action, operator_id, staff_id, from_status, to_status, content "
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
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM event_review")
            rv_after = cur.fetchone()
        rec.note(
            "数据库落库结果",
            f"- disposal_feedback 新行：`{json.dumps(fb_row_after, ensure_ascii=False, default=str)}`\n"
            f"- 任务 68：`{json.dumps(task_after, ensure_ascii=False, default=str)}`\n"
            f"- 事件 178：`{json.dumps(event_after, ensure_ascii=False, default=str)}`\n"
            f"- task_progress 新行：`{json.dumps(progress_new, ensure_ascii=False, default=str)}`\n"
            f"- system_log 新行：`{json.dumps(log_new, ensure_ascii=False, default=str)}`\n"
            f"- 计数变化：feedback {feedback_count_before}/{feedback_max_before} → {fb_after}；"
            f"progress {progress_count_before}/{progress_max_before} → {tp_after}；"
            f"log {log_count_before}/{log_max_before} → {log_after}；"
            f"review {review_count_before}/{review_max_before} → {rv_after}",
        )
        rec.check(
            "disposal_feedback 总数 +1、新增行 id == feedbackId 且 task_id=68/submitter_id=3/staff_id=2/content/result/media_paths 为空（JSON null）",
            int(fb_row_after["id"]) == feedback_id
            and fb_row_after["task_id"] == TASK_ID
            and fb_row_after["submitter_id"] == OPERATOR_ID
            and fb_row_after["staff_id"] == STAFF_ID
            and fb_row_after["content"] == CONTENT
            and fb_row_after["result"] == RESULT
            and fb_row_after["media_paths"] in (None, "null", "[]")
            and fb_row_after["created_at"] is not None
            and int(fb_after["c"]) == feedback_count_before + 1
            and int(fb_after["m"]) == feedback_id,
            f"row={fb_row_after} after={fb_after}",
        )
        db_submitted = task_after["submitted_at"] if task_after else None
        rec.check(
            "任务 68 status=pending_recheck / submitted_at 非空且与响应相差 < 2 秒 / finished_at IS NULL",
            task_after is not None
            and task_after["status"] == "pending_recheck"
            and db_submitted is not None
            and submitted_resp is not None
            and abs((db_submitted.replace(tzinfo=submitted_resp.tzinfo) - submitted_resp).total_seconds()) < 2
            and task_after["finished_at"] is None
            and int(task_after["handler_staff_id"]) == STAFF_ID,
            f"task_after={task_after}",
        )
        rec.check(
            "事件 178 status == pending_recheck",
            event_after is not None and event_after["status"] == "pending_recheck",
            f"event_after={event_after}",
        )
        new_progress = progress_new[-1] if progress_new else {}
        rec.check(
            "task_progress 总数 +1，新增行 action=submit / task_id=68 / operator_id=3 / staff_id=2 / processing→pending_recheck / content=提交处置反馈",
            len(progress_new) == 1
            and int(tp_after["c"]) == progress_count_before + 1
            and int(tp_after["m"]) == int(new_progress.get("id"))
            and int(tp_after["m"]) > progress_max_before
            and new_progress.get("task_id") == TASK_ID
            and new_progress.get("action") == "submit"
            and new_progress.get("operator_id") == OPERATOR_ID
            and new_progress.get("staff_id") == STAFF_ID
            and new_progress.get("from_status") == "processing"
            and new_progress.get("to_status") == "pending_recheck"
            and new_progress.get("content") == "提交处置反馈",
            f"new={progress_new} after={tp_after}",
        )
        new_log = log_new[-1] if log_new else {}
        detail_obj = _log_detail(new_log.get("detail")) if new_log else {}
        rec.check(
            "system_log 总数 +1，新增行 module=task / action=task.feedback / user_id=3 / target_type=task / target_id=68 / success=1，detail 含 fromStatus/toStatus/feedbackId",
            len(log_new) == 1
            and int(log_after["c"]) == log_count_before + 1
            and int(log_after["m"]) == int(new_log.get("id"))
            and int(log_after["m"]) > log_max_before
            and new_log.get("module") == "task"
            and new_log.get("action") == "task.feedback"
            and new_log.get("user_id") == OPERATOR_ID
            and new_log.get("target_type") == "task"
            and new_log.get("target_id") == str(TASK_ID)
            and int(new_log.get("success")) == 1
            and detail_obj.get("fromStatus") == "processing"
            and detail_obj.get("toStatus") == "pending_recheck"
            and detail_obj.get("feedbackId") == feedback_id,
            f"new_log={new_log} detail={detail_obj} after={log_after}",
        )
        rec.check(
            "event_review 总数与最大 id 不变",
            int(rv_after["c"]) == review_count_before and int(rv_after["m"]) == review_max_before,
            f"before={review_count_before}/{review_max_before} after={rv_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if ws is not None:
            ws.stop()
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-11-06 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
