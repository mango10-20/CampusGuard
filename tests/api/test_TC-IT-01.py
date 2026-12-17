r"""TC-IT-01 WebSocket 鉴权（服务端部分）：握手校验 token 与账号状态，非法一律 4401。

断言：不带 token、篡改签名 token、过期 token、账号停用、账号已删除均以关闭码 4401
结束且不接收任何业务消息；合法 token 可连接、非 ping 文本被忽略、ping 收到 pong；
探针过程不改变数据库。

断言来源：openspec/specs/realtime-push/spec.md「WebSocket 连接鉴权与心跳」、
docs/04 §9、tests/CASES.md TC-IT-01。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-IT-01.py -q
"""

from __future__ import annotations

import base64
import hashlib
import hmac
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
REPORT_PATH = REPORT_DIR / f"run_TC-IT-01_{RUN_TS}.md"

DISABLED_USER_ID = 5  # post-lib
DELETED_USER_ID = 6  # post-fire

# 无头 WebSocket 探针（Node 原生 WebSocket）：
# 参数 __NOTOKEN__ 表示不带 token；输出 OPEN / MSG <text> / CLOSE <code> / ERROR / TIMEOUT；
# stdin 支持 ping / hello / stop 指令
NODE_WS_PROBE = r"""
const raw = process.argv[1];
const noToken = raw === '__NOTOKEN__';
const url = noToken ? 'ws://127.0.0.1:8000/ws' : 'ws://127.0.0.1:8000/ws?token=' + encodeURIComponent(raw);
function out(line) { process.stdout.write(line + '\n'); }
let ws;
try { ws = new WebSocket(url); } catch (e) { out('ERROR'); process.exit(0); }
ws.addEventListener('open', () => out('OPEN'));
ws.addEventListener('message', (e) => out('MSG ' + String(e.data)));
ws.addEventListener('close', (e) => { out('CLOSE ' + e.code); process.exit(0); });
ws.addEventListener('error', () => out('ERROR'));
process.stdin.on('data', (d) => {
  const s = String(d).trim();
  if (s === 'ping' || s === 'hello') {
    try { ws.send(s); } catch (e) {}
  } else if (s === 'stop') {
    try { ws.close(); } catch (e) {}
    setTimeout(() => process.exit(0), 200);
  }
});
setTimeout(() => { out('TIMEOUT'); try { ws.close(); } catch (e) {} setTimeout(() => process.exit(0), 200); }, 8000);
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


def _jwt_secret():
    env_file = ROOT / "server" / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("JWT_SECRET="):
                return line.split("=", 1)[1].strip()
    return "dev-secret-change-me"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _make_expired_token(secret: str, sub: int = 1) -> str:
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {"sub": str(sub), "iat": now - 7200, "exp": now - 3600}
    seg = (
        _b64url(json.dumps(header, separators=(",", ":")).encode("utf-8"))
        + "."
        + _b64url(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    )
    sig = hmac.new(secret.encode("utf-8"), seg.encode("ascii"), hashlib.sha256).digest()
    return seg + "." + _b64url(sig)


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
            f"# TC-IT-01 执行报告（WS 鉴权） {RUN_TS}",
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
    """通过 node 子进程建立一条 WebSocket 连接，后台线程收集输出行。"""

    def __init__(self, token: str | None):
        arg = token if token else "__NOTOKEN__"
        self.proc = subprocess.Popen(
            ["node", "-e", NODE_WS_PROBE, arg],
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


def _login(client, username, password):
    resp = client.post("/auth/login", json={"username": username, "password": password})
    body = resp.json() if resp.content else {}
    data = body.get("data") if isinstance(body.get("data"), dict) else {}
    return resp, body, data


def _close_code(line):
    if line and line.startswith("CLOSE "):
        try:
            return int(line.split(" ", 1)[1].strip())
        except Exception:
            return None
    return None


def test_TC_IT_01_ws_auth():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-IT-01.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    disabled_user_restore = False
    deleted_user_restore = False
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)

        # ---- 登录三个账号 ----
        r_admin, b_admin, d_admin = _login(client, "admin", "Admin@123")
        token_admin = d_admin.get("token")
        r_lib, b_lib, d_lib = _login(client, "post-lib", "Post@123")
        token_lib = d_lib.get("token")
        r_fire, b_fire, d_fire = _login(client, "post-fire", "Post@123")
        token_fire = d_fire.get("token")
        rec.note(
            "登录账号",
            f"- admin：HTTP {r_admin.status_code} code={b_admin.get('code')} token={'有' if token_admin else '无'}\n"
            f"- post-lib：HTTP {r_lib.status_code} code={b_lib.get('code')} token={'有' if token_lib else '无'}\n"
            f"- post-fire：HTTP {r_fire.status_code} code={b_fire.get('code')} token={'有' if token_fire else '无'}",
        )
        if not rec.check(
            "admin / post-lib / post-fire 登录均 HTTP 200 / code == 0 且 token 非空",
            r_admin.status_code == 200 and b_admin.get("code") == 0 and isinstance(token_admin, str) and token_admin
            and r_lib.status_code == 200 and b_lib.get("code") == 0 and isinstance(token_lib, str) and token_lib
            and r_fire.status_code == 200 and b_fire.get("code") == 0 and isinstance(token_fire, str) and token_fire,
            f"admin={r_admin.status_code}/{b_admin.get('code')} lib={r_lib.status_code}/{b_lib.get('code')} "
            f"fire={r_fire.status_code}/{b_fire.get('code')}",
        ):
            return

        # ---- 执行前数据库计数（探针不得改变业务数据）----
        with conn.cursor() as cur:
            counts_before = {}
            for table in ("system_log", "event", "disposal_task"):
                cur.execute(f"SELECT COUNT(*) AS c FROM {table}")
                counts_before[table] = int(cur.fetchone()["c"])

        # ---- ① 不带 token ----
        probe = WsProbe(None)
        try:
            line = probe.wait_for(lambda l: l.startswith("CLOSE ") or l == "TIMEOUT", timeout=6.0)
            lines = probe.snapshot()
        finally:
            probe.stop()
        rec.note("① 不带 token 连接", f"- 输出：`{json.dumps(lines, ensure_ascii=False)}`")
        rec.check(
            "① 不带 token：关闭码 4401 且未收到任何业务消息",
            _close_code(line) == 4401 and not any(l.startswith("MSG ") for l in lines),
            f"close={line} lines={lines}",
        )

        # ---- ② 篡改签名 token ----
        parts = token_admin.split(".")
        bad_sig = ("B" if parts[2][0] != "B" else "C") + parts[2][1:]
        tampered = parts[0] + "." + parts[1] + "." + bad_sig
        probe = WsProbe(tampered)
        try:
            line = probe.wait_for(lambda l: l.startswith("CLOSE ") or l == "TIMEOUT", timeout=6.0)
            lines = probe.snapshot()
        finally:
            probe.stop()
        rec.note("② 篡改签名 token 连接", f"- 输出：`{json.dumps(lines, ensure_ascii=False)}`")
        rec.check(
            "② 篡改 token：关闭码 4401 且未收到任何业务消息",
            _close_code(line) == 4401 and not any(l.startswith("MSG ") for l in lines),
            f"close={line} lines={lines}",
        )

        # ---- ③ 自签过期 token ----
        expired = _make_expired_token(_jwt_secret(), sub=1)
        probe = WsProbe(expired)
        try:
            line = probe.wait_for(lambda l: l.startswith("CLOSE ") or l == "TIMEOUT", timeout=6.0)
            lines = probe.snapshot()
        finally:
            probe.stop()
        rec.note("③ 过期 token 连接", f"- 输出：`{json.dumps(lines, ensure_ascii=False)}`")
        rec.check(
            "③ 过期 token：关闭码 4401 且未收到任何业务消息",
            _close_code(line) == 4401 and not any(l.startswith("MSG ") for l in lines),
            f"close={line} lines={lines}",
        )

        # ---- ④ 停用账号 token ----
        with conn.cursor() as cur:
            cur.execute("UPDATE user SET status=0 WHERE id=%s", (DISABLED_USER_ID,))
            disable_rows = cur.rowcount
            cur.execute("SELECT id, username, status FROM user WHERE id=%s", (DISABLED_USER_ID,))
            lib_after = cur.fetchone()
        disabled_user_restore = True
        rec.note(
            "④ 停用 post-lib",
            f"- `UPDATE user SET status=0 WHERE id={DISABLED_USER_ID}` 影响 {disable_rows} 行；当前 `{lib_after}`",
        )
        rec.check(
            "前置：post-lib 账号停用成功",
            disable_rows == 1 and lib_after is not None and int(lib_after["status"]) == 0,
            f"rows={disable_rows} row={lib_after}",
        )
        probe = WsProbe(token_lib)
        try:
            line = probe.wait_for(lambda l: l.startswith("CLOSE ") or l == "TIMEOUT", timeout=6.0)
            lines = probe.snapshot()
        finally:
            probe.stop()
        rec.note("④ 停用账号 token 连接", f"- 输出：`{json.dumps(lines, ensure_ascii=False)}`")
        rec.check(
            "④ 停用账号 token：关闭码 4401 且未收到任何业务消息",
            _close_code(line) == 4401 and not any(l.startswith("MSG ") for l in lines),
            f"close={line} lines={lines}",
        )
        with conn.cursor() as cur:
            cur.execute("UPDATE user SET status=1 WHERE id=%s", (DISABLED_USER_ID,))
            cur.execute("SELECT id, username, status FROM user WHERE id=%s", (DISABLED_USER_ID,))
            lib_restored = cur.fetchone()
        disabled_user_restore = False
        rec.note("④ 恢复 post-lib", f"- 当前 `{lib_restored}`")
        rec.check(
            "④ 恢复 post-lib status=1",
            lib_restored is not None and int(lib_restored["status"]) == 1,
            f"row={lib_restored}",
        )

        # ---- ⑤ 已删除账号 token ----
        with conn.cursor() as cur:
            cur.execute("UPDATE user SET deleted_at=NOW() WHERE id=%s", (DELETED_USER_ID,))
            delete_rows = cur.rowcount
            cur.execute("SELECT id, username, status, deleted_at FROM user WHERE id=%s", (DELETED_USER_ID,))
            fire_after = cur.fetchone()
        deleted_user_restore = True
        rec.note(
            "⑤ 逻辑删除 post-fire",
            f"- `UPDATE user SET deleted_at=NOW() WHERE id={DELETED_USER_ID}` 影响 {delete_rows} 行；当前 `{fire_after}`",
        )
        rec.check(
            "前置：post-fire 账号逻辑删除成功",
            delete_rows == 1 and fire_after is not None and fire_after["deleted_at"] is not None,
            f"rows={delete_rows} row={fire_after}",
        )
        probe = WsProbe(token_fire)
        try:
            line = probe.wait_for(lambda l: l.startswith("CLOSE ") or l == "TIMEOUT", timeout=6.0)
            lines = probe.snapshot()
        finally:
            probe.stop()
        rec.note("⑤ 已删除账号 token 连接", f"- 输出：`{json.dumps(lines, ensure_ascii=False)}`")
        rec.check(
            "⑤ 已删除账号 token：关闭码 4401 且未收到任何业务消息",
            _close_code(line) == 4401 and not any(l.startswith("MSG ") for l in lines),
            f"close={line} lines={lines}",
        )
        with conn.cursor() as cur:
            cur.execute("UPDATE user SET deleted_at=NULL WHERE id=%s", (DELETED_USER_ID,))
            cur.execute("SELECT id, username, status, deleted_at FROM user WHERE id=%s", (DELETED_USER_ID,))
            fire_restored = cur.fetchone()
        deleted_user_restore = False
        rec.note("⑤ 恢复 post-fire", f"- 当前 `{fire_restored}`")
        rec.check(
            "⑤ 恢复 post-fire deleted_at=NULL",
            fire_restored is not None and fire_restored["deleted_at"] is None,
            f"row={fire_restored}",
        )

        # ---- ⑥ 合法 token：连接成功、忽略非 ping、ping 收 pong ----
        probe = WsProbe(token_admin)
        try:
            opened = probe.wait_for(lambda l: l == "OPEN", timeout=6.0)
            rec.check("⑥ 合法 admin token 连接成功（OPEN）", opened is not None, f"lines={probe.snapshot()}")
            probe.send("hello")
            time.sleep(0.6)
            mid_lines = probe.snapshot()
            rec.check(
                "⑥ 发送 hello 后 600ms 内无任何消息且连接未关闭",
                opened is not None
                and not any(l.startswith("MSG ") for l in mid_lines)
                and not any(l.startswith("CLOSE ") for l in mid_lines),
                f"lines={mid_lines}",
            )
            probe.send("ping")
            pong = probe.wait_for(lambda l: l.startswith("MSG "), timeout=5.0)
            time.sleep(0.3)
            lines = probe.snapshot()
            rec.note("⑥ 合法 token 心跳", f"- 输出：`{json.dumps(lines, ensure_ascii=False)}`")
            rec.check(
                "⑥ 发送 ping 收到唯一一条文本 pong",
                pong == "MSG pong" and len([l for l in lines if l.startswith("MSG ")]) == 1,
                f"pong={pong} lines={lines}",
            )
        finally:
            probe.stop()

        # ---- 探针不改变数据库 ----
        with conn.cursor() as cur:
            counts_after = {}
            for table in ("system_log", "event", "disposal_task"):
                cur.execute(f"SELECT COUNT(*) AS c FROM {table}")
                counts_after[table] = int(cur.fetchone()["c"])
        rec.note("数据库计数", f"- 前：`{counts_before}`\n- 后：`{counts_after}`")
        rec.check(
            "探针过程 system_log / event / disposal_task 总数不变",
            counts_after == counts_before,
            f"before={counts_before} after={counts_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            try:
                with conn.cursor() as cur:
                    if disabled_user_restore:
                        cur.execute("UPDATE user SET status=1 WHERE id=%s", (DISABLED_USER_ID,))
                    if deleted_user_restore:
                        cur.execute("UPDATE user SET deleted_at=NULL WHERE id=%s", (DELETED_USER_ID,))
            except Exception:
                pass
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-IT-01 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
