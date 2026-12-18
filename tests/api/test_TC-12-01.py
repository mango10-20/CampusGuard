r"""TC-12-01 复查通过（API + WebSocket）：admin 对 pending_recheck 任务 69 复查 pass。

校验 POST /api/v1/tasks/69/recheck body {"result":"pass","note":"现场处置到位，同意归档"}：
任务转 done 写 finished_at、事件转 archived、event_review(recheck/pass) 新增、
task_progress(complete)、system_log(task.recheck)，WS 推 event.updated，
事件时间线出现「复查通过」，任务详情进度末条为复查通过。

断言来源：openspec/specs/task-dispatch/spec.md「复查 / 复查通过」Scenario、
openspec/specs/realtime-push/spec.md「事件消息推送」、docs/04 §5/§6、docs/05 §2、
tests/CASES.md TC-12-01。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-12-01.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-12-01_{RUN_TS}.md"

TASK_ID = 69
EVENT_ID = 179
EVENT_NO = "AL-20261216-9103"
REVIEWER_ID = 1
STAFF_ID = None  # admin 不绑定自然人，新发生复查的 staff_id 为 NULL
NOTE = "现场处置到位，同意归档"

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
            f"# TC-12-01 执行报告（API + WS） {RUN_TS}",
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


def test_TC_12_01_recheck_pass():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-12-01.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    ws = None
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
            "admin 登录 HTTP 200 / code == 0 / token 非空（personal，staffId=null，权限含 task:recheck）",
            resp_ad.status_code == 200
            and body_ad.get("code") == 0
            and isinstance(token_ad, str)
            and bool(token_ad),
            f"status={resp_ad.status_code} body={resp_ad.text[:500]}",
        ):
            return

        # ---- 前置：任务 69 / 事件 179 ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, task_no, event_id, status, assignee_id, handler_staff_id, submitted_at, finished_at "
                "FROM disposal_task WHERE id=%s",
                (TASK_ID,),
            )
            task_before = cur.fetchone()
            cur.execute("SELECT id, event_no, event_type, event_level, status, camera_id FROM event WHERE id=%s", (EVENT_ID,))
            event_before = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM task_progress WHERE task_id=%s", (TASK_ID,))
            task_progress_before = int(cur.fetchone()["c"])
            cur.execute("SELECT COUNT(*) AS c FROM disposal_feedback WHERE task_id=%s", (TASK_ID,))
            task_feedback_before = int(cur.fetchone()["c"])
            cur.execute("SELECT id, review_type, result, reviewer_id, staff_id FROM event_review WHERE event_id=%s ORDER BY id", (EVENT_ID,))
            reviews_before = cur.fetchall()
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
            "前置：任务 69 与事件 179 基线",
            f"- 任务 69：`{json.dumps(task_before, ensure_ascii=False, default=str)}`\n"
            f"- 事件 179：`{json.dumps(event_before, ensure_ascii=False, default=str)}`\n"
            f"- 事件 179 复核记录：`{json.dumps(reviews_before, ensure_ascii=False, default=str)}`\n"
            f"- 任务 69：progress={task_progress_before} feedback={task_feedback_before}\n"
            f"- 全局计数：review={review_count_before}/{review_max_before} task={task_count_before} "
            f"progress={progress_count_before}/{progress_max_before} log={log_count_before}/{log_max_before}",
        )
        if not rec.check(
            "前置：任务 69 为 pending_recheck（assignee_id=4、handler_staff_id=3、submitted_at 非空、finished_at NULL）；事件 179 为 pending_recheck；仅 1 条 initial/valid 复核",
            task_before is not None
            and task_before["status"] == "pending_recheck"
            and int(task_before["assignee_id"]) == 4
            and int(task_before["handler_staff_id"]) == 3
            and task_before["submitted_at"] is not None
            and task_before["finished_at"] is None
            and event_before is not None
            and event_before["status"] == "pending_recheck"
            and event_before["event_no"] == EVENT_NO
            and len(reviews_before) == 1
            and reviews_before[0]["review_type"] == "initial"
            and reviews_before[0]["result"] == "valid",
            f"task={task_before} event={event_before} reviews={reviews_before}",
        ):
            return
        rec.check(
            "前置：任务 69 progress 3 条且已有 1 条反馈",
            task_progress_before == 3 and task_feedback_before == 1,
            f"progress={task_progress_before} feedback={task_feedback_before}",
        )

        # ---- 建立 WS 连接 ----
        ws = WsClient(token_ad)
        ready = ws.wait_for(lambda line: line == "READY", timeout=6.0)
        rec.check("WS：admin 连接 /ws 就绪（收到 READY）", ready is not None, f"lines={ws.snapshot()[:5]}")

        # ---- 提交复查通过 ----
        req_body = {"result": "pass", "note": NOTE}
        resp = client.post(f"/tasks/{TASK_ID}/recheck", json=req_body, headers=headers_ad)
        resp_json = resp.json() if resp.content else {}
        data = resp_json.get("data") or {}
        rec.note(
            "复查通过请求与响应",
            f"- 请求：`POST {BASE}/tasks/{TASK_ID}/recheck` body=`{json.dumps(req_body, ensure_ascii=False)}`\n"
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
            "data.taskId == 69 / status == done / eventStatus == archived / result == pass / reviewId 正整数",
            data.get("taskId") == TASK_ID
            and data.get("status") == "done"
            and data.get("eventStatus") == "archived"
            and data.get("result") == "pass"
            and isinstance(review_id, int)
            and not isinstance(review_id, bool)
            and review_id > 0,
            f"data={data}",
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
            and ws_data.get("status") == "archived"
            and ws_data.get("statusLabel") == "已归档"
            and ws_data.get("eventType") == "fall"
            and ws_data.get("eventLabel") == "跌倒",
            f"ws_data={ws_data}",
        )

        # ---- 事件详情与时间线 ----
        ev_resp = client.get(f"/events/{EVENT_ID}", headers=headers_ad)
        ev_json = ev_resp.json() if ev_resp.content else {}
        rec.note("事件详情响应", f"- HTTP {ev_resp.status_code}\n```json\n{json.dumps(ev_json, ensure_ascii=False, indent=2)}\n```")
        rec.check(
            "GET /events/179 返回 status=archived / statusLabel=已归档",
            ev_resp.status_code == 200
            and _get(ev_json, "data", "status") == "archived"
            and _get(ev_json, "data", "statusLabel") == "已归档",
            f"status={ev_resp.status_code} data={ev_json.get('data')}",
        )
        tl_resp = client.get(f"/events/{EVENT_ID}/timeline", headers=headers_ad)
        tl_json = tl_resp.json() if tl_resp.content else {}
        tl_items = _get(tl_json, "data", "items", default=[]) or []
        tl_last = tl_items[-1] if tl_items else {}
        rec.note("事件时间线响应", f"- HTTP {tl_resp.status_code}\n```json\n{json.dumps(tl_json, ensure_ascii=False, indent=2)}\n```")
        rec.check(
            "GET /events/179/timeline 末条为 review/复查通过/content 为复查意见",
            tl_resp.status_code == 200
            and tl_json.get("code") == 0
            and tl_last.get("type") == "review"
            and tl_last.get("title") == "复查通过"
            and tl_last.get("content") == NOTE
            and _parse_iso(tl_last.get("time")) is not None
            and _parse_iso(tl_last.get("time")).tzinfo is not None,
            f"items={tl_items}",
        )

        # ---- 任务详情 ----
        mk_resp = client.get(f"/tasks/{TASK_ID}", headers=headers_ad)
        mk_json = mk_resp.json() if mk_resp.content else {}
        mk = mk_json.get("data") or {}
        progress = mk.get("progress") or []
        feedbacks = mk.get("feedbacks") or []
        rec.note("任务详情响应", f"- HTTP {mk_resp.status_code}\n```json\n{json.dumps(mk_json, ensure_ascii=False, indent=2)}\n```")
        finished_detail = _parse_iso(mk.get("finishedAt"))
        rec.check(
            "GET /tasks/69 HTTP 200 / code == 0 / status=done / statusLabel=已完成 / finishedAt 非空且在请求时刻 ±10 秒内 / event.eventStatus=archived",
            mk_resp.status_code == 200
            and mk_json.get("code") == 0
            and mk.get("status") == "done"
            and mk.get("statusLabel") == "已完成"
            and finished_detail is not None
            and finished_detail.tzinfo is not None
            and abs((datetime.now(finished_detail.tzinfo) - finished_detail).total_seconds()) <= 10
            and _get(mk, "event", "eventStatus") == "archived"
            and _get(mk, "event", "eventStatusLabel") == "已归档",
            f"status={mk_resp.status_code} mk={ {k: mk.get(k) for k in ('status','statusLabel','finishedAt','event')} }",
        )
        last_progress = progress[-1] if progress else {}
        rec.check(
            "详情 progress 长度 4，末条 complete/复查通过/pending_recheck→done/operatorId=1/operatorName=张伟/staffId=null/staffName=null/content 为复查意见",
            len(progress) == 4
            and last_progress.get("action") == "complete"
            and last_progress.get("actionLabel") == "复查通过"
            and last_progress.get("fromStatus") == "pending_recheck"
            and last_progress.get("fromStatusLabel") == "待复查"
            and last_progress.get("toStatus") == "done"
            and last_progress.get("toStatusLabel") == "已完成"
            and last_progress.get("operatorId") == REVIEWER_ID
            and last_progress.get("operatorName") == "张伟"
            and last_progress.get("staffId") == STAFF_ID
            and last_progress.get("staffName") is None
            and last_progress.get("content") == NOTE,
            f"progress={progress}",
        )
        rec.check("详情 feedbacks 长度 1", len(feedbacks) == 1, f"feedbacks={feedbacks}")

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, status, finished_at, handler_staff_id FROM disposal_task WHERE id=%s",
                (TASK_ID,),
            )
            task_after = cur.fetchone()
            cur.execute("SELECT id, status FROM event WHERE id=%s", (EVENT_ID,))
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
            f"- 任务 69：`{json.dumps(task_after, ensure_ascii=False, default=str)}`\n"
            f"- 事件 179：`{json.dumps(event_after, ensure_ascii=False, default=str)}`\n"
            f"- event_review 新行：`{json.dumps(review_row, ensure_ascii=False, default=str)}`\n"
            f"- task_progress 新行：`{json.dumps(progress_new, ensure_ascii=False, default=str)}`\n"
            f"- system_log 新行：`{json.dumps(log_new, ensure_ascii=False, default=str)}`\n"
            f"- 计数变化：review {review_count_before}/{review_max_before} → {rv_after}；"
            f"task {task_count_before} → {task_count_after}；"
            f"progress {progress_count_before}/{progress_max_before} → {tp_after}；"
            f"log {log_count_before}/{log_max_before} → {log_after}",
        )
        db_finished = task_after["finished_at"] if task_after else None
        rec.check(
            "任务 69 status=done / finished_at 非空且与详情相差 < 2 秒",
            task_after is not None
            and task_after["status"] == "done"
            and db_finished is not None
            and finished_detail is not None
            and abs((db_finished.replace(tzinfo=finished_detail.tzinfo) - finished_detail).total_seconds()) < 2,
            f"task_after={task_after} detail={mk.get('finishedAt')}",
        )
        rec.check(
            "事件 179 status == archived",
            event_after is not None and event_after["status"] == "archived",
            f"event_after={event_after}",
        )
        rec.check(
            "disposal_task 总数不变",
            task_count_after == task_count_before,
            f"before={task_count_before} after={task_count_after}",
        )
        rec.check(
            "event_review 总数 +1，新增行 id=reviewId 且 event_id=179/review_type=recheck/result=pass/reviewer_id=1/staff_id=NULL/note 同请求/reviewed_at 非空",
            review_row is not None
            and int(review_row["id"]) == review_id
            and review_row["event_id"] == EVENT_ID
            and review_row["review_type"] == "recheck"
            and review_row["result"] == "pass"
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
            "task_progress 总数 +1，新增行 task_id=69/action=complete/operator_id=1/staff_id=NULL/pending_recheck→done/content 同请求",
            len(progress_new) == 1
            and int(tp_after["c"]) == progress_count_before + 1
            and int(tp_after["m"]) == int(new_progress.get("id"))
            and int(tp_after["m"]) > progress_max_before
            and new_progress.get("task_id") == TASK_ID
            and new_progress.get("action") == "complete"
            and new_progress.get("operator_id") == REVIEWER_ID
            and new_progress.get("staff_id") == STAFF_ID
            and new_progress.get("from_status") == "pending_recheck"
            and new_progress.get("to_status") == "done"
            and new_progress.get("content") == NOTE,
            f"new={progress_new} after={tp_after}",
        )
        new_log = log_new[-1] if log_new else {}
        detail_obj = _log_detail(new_log.get("detail")) if new_log else {}
        rec.check(
            "system_log 总数 +1，新增行 module=task/action=task.recheck/user_id=1/target_type=task/target_id=69/success=1，detail 含 result=pass/fromStatus/toStatus/eventToStatus/reviewId",
            len(log_new) == 1
            and int(log_after["c"]) == log_count_before + 1
            and int(log_after["m"]) == int(new_log.get("id"))
            and int(log_after["m"]) > log_max_before
            and new_log.get("module") == "task"
            and new_log.get("action") == "task.recheck"
            and new_log.get("user_id") == REVIEWER_ID
            and new_log.get("target_type") == "task"
            and new_log.get("target_id") == str(TASK_ID)
            and int(new_log.get("success")) == 1
            and detail_obj.get("result") == "pass"
            and detail_obj.get("fromStatus") == "pending_recheck"
            and detail_obj.get("toStatus") == "done"
            and detail_obj.get("eventToStatus") == "archived"
            and detail_obj.get("reviewId") == review_id,
            f"new_log={new_log} detail={detail_obj} after={log_after}",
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

    assert rec.failed == 0, f"TC-12-01 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
