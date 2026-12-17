r"""TC-IT-06 事件幂等：同一 eventKey 活跃期重复 open 不重复建事件/媒体/推送，关闭后再 open 建新事件。

覆盖：
- 首次 open 建 1 条 pending 事件 + 1 条 snapshot 媒体，admin 收到 1 条 event.new；
- 相同 open 重试返回 created=false、eventId/eventNo 相同，行数/媒体/字段不变，不重推 event.new；
- 同 key 的 update/close 返回 created=false，更新字段与片段媒体但不推 event.new/event.updated；
- close 后再 open 建新事件 created=true、新 eventId/eventNo，旧事件 end_time 非空、新事件 pending；
- 全局 event +2、event_media +3，disposal_task/event_review/system_log 总数与最大 id 不变。

断言来源：openspec/specs/detection-ingest/spec.md「同一 eventKey 活跃期幂等」、
openspec/specs/realtime-push/spec.md「事件消息推送」、tests/CASES.md TC-IT-06。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-IT-06.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-IT-06_{RUN_TS}.md"

DEFAULT_INTERNAL_TOKEN = "campusguard-internal-dev-token"
START_TIME = "2026-12-17T12:30:00+08:00"
START_LOCAL = datetime(2026, 12, 17, 12, 30, 0)
CLOSE_END_TIME = "2026-12-17T12:31:06+08:00"
CLOSE_END_LOCAL = datetime(2026, 12, 17, 12, 31, 6)
DAY = "20261217"
SNAPSHOT_PATH = "snapshots/tc-it-06-a.jpg"
CLIP_PATH = "clips/tc-it-06-a.mp4"
TABLES = ("event", "event_media", "disposal_task", "event_review", "system_log")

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
setTimeout(() => { try { ws.close(); } catch (err) {} setTimeout(() => process.exit(0), 300); }, 30000);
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


def _internal_token():
    """读取 server/.env 的 INTERNAL_TOKEN，未配置时用开发默认值（与 app.core.config 一致）。"""
    env_file = ROOT / "server" / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("INTERNAL_TOKEN="):
                value = line.split("=", 1)[1].strip()
                if value:
                    return value
    return DEFAULT_INTERNAL_TOKEN


def _table_stats(conn):
    stats = {}
    with conn.cursor() as cur:
        for table in TABLES:
            cur.execute(f"SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM {table}")
            row = cur.fetchone()
            stats[table] = {"count": int(row["c"]), "max_id": int(row["m"])}
    return stats


def _next_event_no(conn, day):
    """按 spec 计算当日下一个编号：该日期已有编号最大数字后缀 +1，无则 0001。"""
    prefix = f"AL-{day}-"
    with conn.cursor() as cur:
        cur.execute("SELECT event_no FROM event WHERE event_no LIKE %s", (f"{prefix}%",))
        rows = cur.fetchall()
    max_seq = 0
    for row in rows:
        suffix = row["event_no"].rsplit("-", 1)[-1]
        if suffix.isdigit():
            max_seq = max(max_seq, int(suffix))
    return f"{prefix}{max_seq + 1:04d}"


def _event_row(conn, event_id):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, event_no, event_key, camera_id, rule_id, event_type, event_level, status, "
            "start_time, end_time, duration_sec, confidence, snapshot_path FROM event WHERE id=%s",
            (event_id,),
        )
        return cur.fetchone()


def _media_rows(conn, event_id):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, media_type, path, offset_sec, file_size FROM event_media "
            "WHERE event_id=%s ORDER BY id",
            (event_id,),
        )
        return cur.fetchall()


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
            f"# TC-IT-06 执行报告（API + WS） {RUN_TS}",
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


def _json(resp):
    try:
        return resp.json() if resp.content else {}
    except Exception:
        return {}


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

    def count_env(self, msg_type, event_id=None, event_ids=None):
        """统计指定类型信封数量，可按 data.eventId 过滤单值或集合。"""
        total = 0
        for env in self.envelopes():
            if env.get("type") != msg_type:
                continue
            data = env.get("data") if isinstance(env.get("data"), dict) else {}
            eid = data.get("eventId")
            if event_id is not None and eid != event_id:
                continue
            if event_ids is not None and eid not in event_ids:
                continue
            total += 1
        return total


def test_TC_IT_06_event_idempotency():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-IT-06.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    ws_admin = None
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        token = _internal_token()
        headers = {"X-Internal-Token": token}

        # ---- 前置：admin 登录与 /ws 连接 ----
        login_resp = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        login_json = _json(login_resp)
        admin_jwt = _get(login_json, "data", "token")
        rec.note(
            "前置：admin 登录",
            f"- HTTP {login_resp.status_code} code={login_json.get('code')} "
            f"permissions含event:view={isinstance(_get(login_json, 'data', 'user', 'permissions'), list) and 'event:view' in _get(login_json, 'data', 'user', 'permissions', default=[])}",
        )
        if not rec.check(
            "前置：admin 登录 HTTP 200 / code == 0 / token 非空且具备 event:view",
            login_resp.status_code == 200
            and login_json.get("code") == 0
            and isinstance(admin_jwt, str)
            and len(admin_jwt) > 0
            and "event:view" in (_get(login_json, "data", "user", "permissions", default=[]) or []),
            f"status={login_resp.status_code} body={login_resp.text[:300]}",
        ):
            return

        ws_admin = WsClient(admin_jwt)
        if not rec.check(
            "前置：admin WS 连接就绪",
            ws_admin.wait_ready(),
            f"lines={ws_admin.snapshot()[:3]}",
        ):
            return

        # ---- 选择启用的摄像头与规则组合 ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT c.id AS camera_id, c.code AS camera_code, c.name AS camera_name, "
                "r.id AS rule_id, r.event_type AS event_type "
                "FROM detection_rule r JOIN camera c ON c.id = r.camera_id "
                "WHERE r.enabled = 1 AND c.enabled = 1 ORDER BY r.id, c.id LIMIT 1"
            )
            combo = cur.fetchone()
        rec.note("前置：摄像头与规则组合", f"- `{json.dumps(combo, ensure_ascii=False, default=str)}`")
        if not rec.check(
            "前置：存在启用的摄像头与规则组合（cameraId/cameraCode/cameraName/ruleId/eventType）",
            combo is not None and combo["camera_code"] and combo["camera_name"]
            and combo["rule_id"] and combo["event_type"],
            f"combo={combo}",
        ):
            return

        event_key = f"TC-IT-06|{combo['camera_code']}|{combo['rule_id']}|{combo['event_type']}|{RUN_TS}"
        base_body = {
            "eventKey": event_key,
            "cameraCode": combo["camera_code"],
            "ruleId": int(combo["rule_id"]),
            "eventType": combo["event_type"],
            "startTime": START_TIME,
        }
        open_body = {
            **base_body,
            "state": "open",
            "eventLevel": "high",
            "confidence": 0.813,
            "snapshotPath": SNAPSHOT_PATH,
        }

        stats_before = _table_stats(conn)
        rec.note(
            "执行前表统计与测试 eventKey",
            f"- eventKey=`{event_key}`\n```json\n{json.dumps(stats_before, ensure_ascii=False, indent=2)}\n```",
        )

        # ================= ① 首次 open =================
        expected_no1 = _next_event_no(conn, DAY)
        resp1 = client.post("/infer/events", headers=headers, json=open_body)
        json1 = _json(resp1)
        data1 = json1.get("data") or {}
        rec.note(
            "① 首次 open 请求与响应",
            f"- 请求 body=`{json.dumps(open_body, ensure_ascii=False)}`\n"
            f"- 期望编号：`{expected_no1}`\n"
            f"- 响应：HTTP {resp1.status_code}\n```json\n{json.dumps(json1, ensure_ascii=False, indent=2)}\n```",
        )
        first_ok = rec.check(
            "① 首次 open：HTTP 200 / code == 0 / message == ok / data 恰好 3 键 {eventId,eventNo,created} / created=true / eventId 正整数 / eventNo 等于当日下一编号",
            resp1.status_code == 200
            and json1.get("code") == 0
            and json1.get("message") == "ok"
            and isinstance(data1, dict)
            and set(data1.keys()) == {"eventId", "eventNo", "created"}
            and data1.get("created") is True
            and isinstance(data1.get("eventId"), int)
            and data1.get("eventId") > 0
            and data1.get("eventNo") == expected_no1,
            f"status={resp1.status_code} body={resp1.text[:500]} expectedNo={expected_no1}",
        )
        if not first_ok:
            return
        id1 = int(data1["eventId"])
        no1 = data1["eventNo"]

        # ② WS：admin 收到 event.new
        env1 = ws_admin.wait_env("event.new", lambda d: d.get("eventId") == id1, timeout=6.0)
        rec.note("① WS：admin 收到 event.new", f"- `{json.dumps(env1, ensure_ascii=False)}`")
        env1_data = (env1 or {}).get("data") or {}
        env1_ts = (env1 or {}).get("ts")
        ts1_ok = False
        try:
            ts1_ok = isinstance(env1_ts, str) and datetime.fromisoformat(env1_ts).tzinfo is not None
        except Exception:
            ts1_ok = False
        rec.check(
            "② 首次 open 推送 event.new（ts 带时区；data 恰好 6 键；eventId/eventNo/eventType/eventLevel/cameraName/startTime 正确）",
            env1 is not None
            and ts1_ok
            and isinstance(env1_data, dict)
            and set(env1_data.keys())
            == {"eventId", "eventNo", "eventType", "eventLevel", "cameraName", "startTime"}
            and env1_data.get("eventId") == id1
            and env1_data.get("eventNo") == no1
            and env1_data.get("eventType") == combo["event_type"]
            and env1_data.get("eventLevel") == "high"
            and env1_data.get("cameraName") == combo["camera_name"]
            and env1_data.get("startTime") == START_TIME,
            f"env={env1} combo={combo}",
        )

        # ③ DB：事件与快照媒体
        row1 = _event_row(conn, id1)
        media1 = _media_rows(conn, id1)
        rec.note(
            "① 数据库：事件与媒体",
            f"- event=`{json.dumps(row1, ensure_ascii=False, default=str)}`\n"
            f"- event_media=`{json.dumps(media1, ensure_ascii=False, default=str)}`",
        )
        rec.check(
            "③ 首次 open 数据库：event_key 正确 / status=pending / end_time NULL / duration_sec=0 / confidence=0.813 / event_level=high / snapshot_path 正确 / start_time=2026-12-17 12:30:00",
            row1 is not None
            and row1["event_key"] == event_key
            and row1["status"] == "pending"
            and row1["end_time"] is None
            and int(row1["duration_sec"]) == 0
            and abs(float(row1["confidence"]) - 0.813) < 1e-9
            and row1["event_level"] == "high"
            and row1["snapshot_path"] == SNAPSHOT_PATH
            and row1["start_time"] == START_LOCAL
            and row1["event_type"] == combo["event_type"],
            f"row={row1}",
        )
        rec.check(
            "③ 首次 open 媒体：该事件 event_media 恰 1 行 media_type=snapshot / path=snapshots/tc-it-06-a.jpg",
            len(media1) == 1
            and media1[0]["media_type"] == "snapshot"
            and media1[0]["path"] == SNAPSHOT_PATH,
            f"media={media1}",
        )
        stats_after_first = _table_stats(conn)
        rec.check(
            "③ 首次 open 全局：event 计数较执行前 +1、event_media 计数较执行前 +1",
            stats_after_first["event"]["count"] == stats_before["event"]["count"] + 1
            and stats_after_first["event_media"]["count"] == stats_before["event_media"]["count"] + 1,
            f"before={stats_before} after_first={stats_after_first}",
        )

        # ================= ④ 相同 open 重试 =================
        resp2 = client.post("/infer/events", headers=headers, json=open_body)
        json2 = _json(resp2)
        data2 = json2.get("data") or {}
        rec.note(
            "④ 相同 open 重试响应",
            f"- 响应：HTTP {resp2.status_code}\n```json\n{json.dumps(json2, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "④ 重试 open：HTTP 200 / code == 0 / data 恰好 3 键 / created=false / eventId 与 eventNo 同首次",
            resp2.status_code == 200
            and json2.get("code") == 0
            and isinstance(data2, dict)
            and set(data2.keys()) == {"eventId", "eventNo", "created"}
            and data2.get("created") is False
            and data2.get("eventId") == id1
            and data2.get("eventNo") == no1,
            f"status={resp2.status_code} body={resp2.text[:500]}",
        )
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM event WHERE event_key=%s", (event_key,))
            key_rows_after_retry = int(cur.fetchone()["c"])
        row1_after_retry = _event_row(conn, id1)
        media1_after_retry = _media_rows(conn, id1)
        stats_after_retry = _table_stats(conn)
        rec.note(
            "④ 重试后数据库状态",
            f"- 该 eventKey 事件行数：{key_rows_after_retry}\n"
            f"- event=`{json.dumps(row1_after_retry, ensure_ascii=False, default=str)}`\n"
            f"- event_media=`{json.dumps(media1_after_retry, ensure_ascii=False, default=str)}`",
        )
        rec.check(
            "④ 重试 open 数据库：该 eventKey 事件行数仍 1 / 全局 event 计数同首次后 / 该事件 event_media 仍 1 行 / 事件行字段与重试前完全一致",
            key_rows_after_retry == 1
            and stats_after_retry["event"]["count"] == stats_after_first["event"]["count"]
            and len(media1_after_retry) == 1
            and row1_after_retry == row1,
            f"key_rows={key_rows_after_retry} before_row={row1} after_row={row1_after_retry} media={media1_after_retry}",
        )
        time.sleep(1.3)
        rec.check(
            "④ 重试 open 后等待 1.3 秒：event.new 中 data.eventId == 首次 id 的数量仍为 1（不重复推送）",
            ws_admin.count_env("event.new", event_id=id1) == 1,
            f"event_new_count={ws_admin.count_env('event.new', event_id=id1)}",
        )

        # ================= ⑤ update =================
        update_body = {**base_body, "state": "update", "durationSec": 60, "confidence": 0.85}
        resp3 = client.post("/infer/events", headers=headers, json=update_body)
        json3 = _json(resp3)
        data3 = json3.get("data") or {}
        rec.note(
            "⑤ update 响应",
            f"- 请求 body=`{json.dumps(update_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp3.status_code}\n```json\n{json.dumps(json3, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "⑤ update：HTTP 200 / code == 0 / data 恰好 3 键 / created=false / eventId 与 eventNo 同首次",
            resp3.status_code == 200
            and json3.get("code") == 0
            and isinstance(data3, dict)
            and set(data3.keys()) == {"eventId", "eventNo", "created"}
            and data3.get("created") is False
            and data3.get("eventId") == id1
            and data3.get("eventNo") == no1,
            f"status={resp3.status_code} body={resp3.text[:500]}",
        )
        row1_after_update = _event_row(conn, id1)
        rec.check(
            "⑤ update 数据库：duration_sec=60 / confidence=0.85",
            row1_after_update is not None
            and int(row1_after_update["duration_sec"]) == 60
            and abs(float(row1_after_update["confidence"]) - 0.85) < 1e-9,
            f"row={row1_after_update}",
        )
        time.sleep(1.3)
        rec.check(
            "⑤ update 后等待 1.3 秒：event.new 数量不变且不收到该事件的 event.updated",
            ws_admin.count_env("event.new", event_id=id1) == 1
            and ws_admin.count_env("event.updated", event_id=id1) == 0,
            f"event_new={ws_admin.count_env('event.new', event_id=id1)} "
            f"event_updated={ws_admin.count_env('event.updated', event_id=id1)}",
        )

        # ================= ⑥ close =================
        close_body = {
            **base_body,
            "state": "close",
            "endTime": CLOSE_END_TIME,
            "durationSec": 66,
            "clipPath": CLIP_PATH,
        }
        resp4 = client.post("/infer/events", headers=headers, json=close_body)
        json4 = _json(resp4)
        data4 = json4.get("data") or {}
        rec.note(
            "⑥ close 响应",
            f"- 请求 body=`{json.dumps(close_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp4.status_code}\n```json\n{json.dumps(json4, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "⑥ close：HTTP 200 / code == 0 / data 恰好 3 键 / created=false / eventId 与 eventNo 同首次",
            resp4.status_code == 200
            and json4.get("code") == 0
            and isinstance(data4, dict)
            and set(data4.keys()) == {"eventId", "eventNo", "created"}
            and data4.get("created") is False
            and data4.get("eventId") == id1
            and data4.get("eventNo") == no1,
            f"status={resp4.status_code} body={resp4.text[:500]}",
        )
        row1_after_close = _event_row(conn, id1)
        media1_after_close = _media_rows(conn, id1)
        rec.note(
            "⑥ close 后数据库状态",
            f"- event=`{json.dumps(row1_after_close, ensure_ascii=False, default=str)}`\n"
            f"- event_media=`{json.dumps(media1_after_close, ensure_ascii=False, default=str)}`",
        )
        rec.check(
            "⑥ close 数据库：旧事件 end_time=2026-12-17 12:31:06 / duration_sec=66 / status 仍 pending",
            row1_after_close is not None
            and row1_after_close["end_time"] == CLOSE_END_LOCAL
            and int(row1_after_close["duration_sec"]) == 66
            and row1_after_close["status"] == "pending",
            f"row={row1_after_close}",
        )
        media_pairs = {(m["media_type"], m["path"]) for m in media1_after_close}
        rec.check(
            "⑥ close 媒体：旧事件 event_media 恰 2 行，含 snapshot 与 clip（media_type=clip / path=clips/tc-it-06-a.mp4）",
            len(media1_after_close) == 2
            and ("snapshot", SNAPSHOT_PATH) in media_pairs
            and ("clip", CLIP_PATH) in media_pairs,
            f"media={media1_after_close}",
        )
        time.sleep(1.3)
        rec.check(
            "⑥ close 后等待 1.3 秒：event.new 数量不变且不收到该事件的 event.updated",
            ws_admin.count_env("event.new", event_id=id1) == 1
            and ws_admin.count_env("event.updated", event_id=id1) == 0,
            f"event_new={ws_admin.count_env('event.new', event_id=id1)} "
            f"event_updated={ws_admin.count_env('event.updated', event_id=id1)}",
        )

        # ================= ⑦ 关闭后同 key 再次 open =================
        expected_no2 = _next_event_no(conn, DAY)
        resp5 = client.post("/infer/events", headers=headers, json=open_body)
        json5 = _json(resp5)
        data5 = json5.get("data") or {}
        rec.note(
            "⑦ 关闭后再次 open 响应",
            f"- 期望编号：`{expected_no2}`\n"
            f"- 响应：HTTP {resp5.status_code}\n```json\n{json.dumps(json5, ensure_ascii=False, indent=2)}\n```",
        )
        reopen_ok = rec.check(
            "⑦ 关闭后再 open：HTTP 200 / code == 0 / data 恰好 3 键 / created=true / eventId 为不同于首次的新正整数 / eventNo 等于当日下一编号",
            resp5.status_code == 200
            and json5.get("code") == 0
            and isinstance(data5, dict)
            and set(data5.keys()) == {"eventId", "eventNo", "created"}
            and data5.get("created") is True
            and isinstance(data5.get("eventId"), int)
            and data5.get("eventId") > 0
            and data5.get("eventId") != id1
            and data5.get("eventNo") == expected_no2
            and data5.get("eventNo") != no1,
            f"status={resp5.status_code} body={resp5.text[:500]} expectedNo={expected_no2}",
        )
        if not reopen_ok:
            return
        id2 = int(data5["eventId"])
        no2 = data5["eventNo"]

        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM event WHERE event_key=%s", (event_key,))
            key_rows_after_reopen = int(cur.fetchone()["c"])
        row2 = _event_row(conn, id2)
        media2 = _media_rows(conn, id2)
        old_row1_final = _event_row(conn, id1)
        rec.note(
            "⑦ 关闭后再 open 数据库状态",
            f"- 该 eventKey 事件行数：{key_rows_after_reopen}\n"
            f"- 新事件=`{json.dumps(row2, ensure_ascii=False, default=str)}`\n"
            f"- 新事件媒体=`{json.dumps(media2, ensure_ascii=False, default=str)}`\n"
            f"- 旧事件=`{json.dumps(old_row1_final, ensure_ascii=False, default=str)}`",
        )
        rec.check(
            "⑦ 数据库：该 event_key 事件行数 2 / 新事件 status=pending、end_time NULL、snapshot_path 正确、event_media 恰 1 行 snapshot / 旧事件 end_time 仍非空",
            key_rows_after_reopen == 2
            and row2 is not None
            and row2["event_key"] == event_key
            and row2["status"] == "pending"
            and row2["end_time"] is None
            and row2["snapshot_path"] == SNAPSHOT_PATH
            and row2["event_type"] == combo["event_type"]
            and len(media2) == 1
            and media2[0]["media_type"] == "snapshot"
            and media2[0]["path"] == SNAPSHOT_PATH
            and old_row1_final is not None
            and old_row1_final["end_time"] is not None,
            f"key_rows={key_rows_after_reopen} row2={row2} media2={media2} old_row1={old_row1_final}",
        )

        # WS：admin 收到新事件的 event.new，且旧事件不重复推送
        env2 = ws_admin.wait_env("event.new", lambda d: d.get("eventId") == id2, timeout=6.0)
        rec.note("⑦ WS：admin 收到新事件 event.new", f"- `{json.dumps(env2, ensure_ascii=False)}`")
        env2_data = (env2 or {}).get("data") or {}
        env2_ts = (env2 or {}).get("ts")
        ts2_ok = False
        try:
            ts2_ok = isinstance(env2_ts, str) and datetime.fromisoformat(env2_ts).tzinfo is not None
        except Exception:
            ts2_ok = False
        rec.check(
            "⑦ 新事件推送 event.new：ts 带时区 / data 恰好 6 键 / eventId=新事件 id / eventNo=新编号 / eventType/eventLevel/cameraName/startTime 正确",
            env2 is not None
            and ts2_ok
            and isinstance(env2_data, dict)
            and set(env2_data.keys())
            == {"eventId", "eventNo", "eventType", "eventLevel", "cameraName", "startTime"}
            and env2_data.get("eventId") == id2
            and env2_data.get("eventNo") == no2
            and env2_data.get("eventType") == combo["event_type"]
            and env2_data.get("eventLevel") == "high"
            and env2_data.get("cameraName") == combo["camera_name"]
            and env2_data.get("startTime") == START_TIME,
            f"env={env2} combo={combo}",
        )
        time.sleep(1.3)
        rec.check(
            "⑦ 等待 1.3 秒：旧事件 event.new 数量仍 1、新事件 event.new 数量为 1、两事件均无 event.updated",
            ws_admin.count_env("event.new", event_id=id1) == 1
            and ws_admin.count_env("event.new", event_id=id2) == 1
            and ws_admin.count_env("event.updated", event_ids={id1, id2}) == 0,
            f"id1_event_new={ws_admin.count_env('event.new', event_id=id1)} "
            f"id2_event_new={ws_admin.count_env('event.new', event_id=id2)} "
            f"event_updated={ws_admin.count_env('event.updated', event_ids={id1, id2})}",
        )

        # ================= 全局汇总断言 =================
        stats_after = _table_stats(conn)
        rec.note(
            "执行后全局表统计",
            f"```json\n{json.dumps(stats_after, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "数据库汇总：event 计数较执行前 +2 且最大 id == 新事件 id；event_media 计数较执行前 +3",
            stats_after["event"]["count"] == stats_before["event"]["count"] + 2
            and stats_after["event"]["max_id"] == id2
            and stats_after["event_media"]["count"] == stats_before["event_media"]["count"] + 3,
            f"before={stats_before} after={stats_after} id2={id2}",
        )
        rec.check(
            "数据库汇总：disposal_task / event_review / system_log 的总数与最大 id 均不变",
            all(
                stats_after[t] == stats_before[t]
                for t in ("disposal_task", "event_review", "system_log")
            ),
            f"before={stats_before} after={stats_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if ws_admin is not None:
            ws_admin.stop()
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-IT-06 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
