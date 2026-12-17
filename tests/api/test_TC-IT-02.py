r"""TC-IT-02 WS 心跳（API + WebSocket）：admin 建立合法 /ws?token= 连接后发送文本 ping 收到文本 pong；
发送 hello 与 {"type":"event.review"} 等非 ping 文本被忽略（不回复、不关闭、不改库），随后再 ping 仍收到 pong。

断言来源：openspec/specs/realtime-push/spec.md「WebSocket 连接鉴权与心跳 / 合法 token 建立连接并心跳 / 客户端非 ping 消息被忽略」、
docs/course/测试用例表.md TC-IT-02、tests/CASES.md TC-IT-02。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-IT-02.py -q
"""

from __future__ import annotations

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
REPORT_PATH = REPORT_DIR / f"run_TC-IT-02_{RUN_TS}.md"

NODE_WS_SCRIPT = r"""
const token = process.argv[1];
const ws = new WebSocket('ws://127.0.0.1:8000/ws?token=' + encodeURIComponent(token));
function out(line) { process.stdout.write(line + '\n'); }
ws.addEventListener('open', () => out('READY'));
ws.addEventListener('message', (e) => out('MSG ' + String(e.data)));
ws.addEventListener('close', (e) => { out('CLOSED ' + e.code); process.exit(0); });
ws.addEventListener('error', () => out('ERROR'));
process.stdin.on('data', (d) => {
  const raw = String(d).replace(/\r?\n$/, '');
  if (raw.startsWith('send:')) {
    try { ws.send(raw.slice(5)); } catch (err) { out('SENDERR ' + String(err)); }
  } else if (raw === 'stop') {
    try { ws.close(); } catch (err) {}
    setTimeout(() => process.exit(0), 300);
  }
});
setTimeout(() => { try { ws.close(); } catch (err) {} setTimeout(() => process.exit(0), 200); }, 20000);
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
            f"# TC-IT-02 执行报告（API + WS） {RUN_TS}",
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


class WsProbe:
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

    def send(self, text: str):
        try:
            if self.proc.stdin:
                self.proc.stdin.write(text + "\n")
                self.proc.stdin.flush()
        except Exception:
            pass

    def wait_for(self, predicate, timeout=8.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for line in self.snapshot():
                if predicate(line):
                    return line
            time.sleep(0.05)
        return None

    def wait_count(self, predicate, count, timeout=8.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            matched = [ln for ln in self.snapshot() if predicate(ln)]
            if len(matched) >= count:
                return matched
            time.sleep(0.05)
        return [ln for ln in self.snapshot() if predicate(ln)]

    def stop(self):
        try:
            self.proc.wait(timeout=0.2)
            return
        except Exception:
            pass
        self.send("stop")
        try:
            self.proc.wait(timeout=3)
        except Exception:
            self.proc.kill()
        self.thread.join(timeout=1)


def _count_max(cur, table):
    cur.execute(f"SELECT COUNT(*) AS c FROM {table}")
    c = cur.fetchone()["c"]
    cur.execute(f"SELECT COALESCE(MAX(id),0) AS m FROM {table}")
    m = cur.fetchone()["m"]
    return c, m


def test_TC_IT_02_ws_heartbeat():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-IT-02.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    ws = None
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            stats_before = {t: _count_max(cur, t) for t in ("event", "event_review", "disposal_task", "task_progress", "system_log")}

        login = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        login_json = login.json() if login.content else {}
        token = (login_json.get("data") or {}).get("token") or ""
        rec.note(
            "前置：admin 登录与基线",
            f"- 登录 HTTP {login.status_code} / code={login_json.get('code')} / token 非空={bool(token)}\n"
            f"- 表计数/最大 id：{stats_before}",
        )
        rec.check(
            "前置：admin 登录成功",
            login.status_code == 200 and login_json.get("code") == 0 and bool(token),
            f"status={login.status_code} body={login.text[:200]}",
        )

        ws = WsProbe(token)
        ready = ws.wait_for(lambda ln: ln == "READY", timeout=8.0)
        rec.check("① WebSocket 连接建立（READY）", ready == "READY", f"lines={ws.snapshot()[:5]}")

        # ① 第一次 ping
        ws.send("send:ping")
        line = ws.wait_for(lambda ln: ln == "MSG pong", timeout=6.0)
        rec.note("① 第一次 ping", f"- 收到行：{ws.snapshot()}")
        rec.check(
            "① 发送 ping 收到文本 pong（内容精确等于 pong，非 JSON 信封）",
            line == "MSG pong",
            f"lines={ws.snapshot()}",
        )
        pongs_after_first = [ln for ln in ws.snapshot() if ln == "MSG pong"]

        # ② 非 ping 文本
        ws.send("send:hello")
        ws.send('send:{"type":"event.review"}')
        time.sleep(1.2)
        lines_after_non_ping = ws.snapshot()
        pongs_after_non_ping = [ln for ln in lines_after_non_ping if ln == "MSG pong"]
        closed_lines = [ln for ln in lines_after_non_ping if ln.startswith("CLOSED")]
        error_lines = [ln for ln in lines_after_non_ping if ln.startswith("ERROR")]
        rec.note(
            "② 发送 hello 与 {\"type\":\"event.review\"} 后等待 1.2 秒",
            f"- 全部行：{lines_after_non_ping}",
        )
        rec.check(
            "② 非 ping 文本被忽略：pong 计数不增加（仍 1 条）、无其他 MSG 帧、连接未关闭、无 ERROR",
            len(pongs_after_non_ping) == 1
            and len(pongs_after_first) == 1
            and len([ln for ln in lines_after_non_ping if ln.startswith("MSG ")]) == 1
            and len(closed_lines) == 0
            and len(error_lines) == 0,
            f"lines={lines_after_non_ping}",
        )

        # ③ 再次 ping
        ws.send("send:ping")
        matched = ws.wait_count(lambda ln: ln == "MSG pong", 2, timeout=6.0)
        rec.note("③ 第二次 ping", f"- 收到行：{ws.snapshot()}")
        rec.check(
            "③ 再次发送 ping 再收到 pong（累计恰 2 条文本 pong），连接保持",
            len(matched) == 2
            and len([ln for ln in ws.snapshot() if ln.startswith("MSG ")]) == 2
            and not any(ln.startswith("CLOSED") for ln in ws.snapshot()),
            f"lines={ws.snapshot()}",
        )

        # ④ 正常关闭
        ws.send("stop")
        closed = ws.wait_for(lambda ln: ln.startswith("CLOSED"), timeout=5.0)
        rec.note("④ 关闭探针", f"- 收到行：{ws.snapshot()}")
        rec.check(
            "④ 关闭连接正常结束（收到 CLOSED 且无 ERROR）",
            closed is not None and not any(ln.startswith("ERROR") for ln in ws.snapshot()),
            f"lines={ws.snapshot()}",
        )

        with conn.cursor() as cur:
            stats_after = {t: _count_max(cur, t) for t in ("event", "event_review", "disposal_task", "task_progress", "system_log")}
        rec.note("数据库：探针前后", f"- {stats_before} -> {stats_after}")
        rec.check(
            "DB：event/event_review/disposal_task/task_progress/system_log 计数与最大 id 均不变（心跳与非 ping 文本不写库）",
            stats_after == stats_before,
            f"before={stats_before} after={stats_after}",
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

    assert rec.failed == 0, f"TC-IT-02(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
