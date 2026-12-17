r"""TC-IT-08 配置同步降级（API/算法集成）：本地桩提供健康检查可用但配置端点断开连接，
运行 vision/infer.py --once 应保留原 YAML、输出中文失败日志并按原配置继续，进程退出 0。

断言来源：openspec/specs/config-sync/spec.md「算法启动拉取与原子落盘 / 业务服务不可用时保留原配置」、
openspec/specs/vision-detection/spec.md「配置加载与启动探活」、docs/course/测试用例表.md TC-IT-08。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-IT-08.py -q
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import pymysql
import yaml

ROOT = Path(__file__).resolve().parents[2]
REPORT_DIR = ROOT / "tests" / "reports"
RUN_TS = datetime.now().strftime("%Y%m%d_%H%M%S")
REPORT_PATH = REPORT_DIR / f"run_TC-IT-08_{RUN_TS}.md"
TEMP_CONFIG = REPORT_DIR / f"tmp_tcit08_config_{RUN_TS}.yaml"
REPO_CONFIG = ROOT / "vision" / "config.yaml"
VISION_PY = os.environ.get("CG_VISION_PY", r"D:\software\Anaconda3\envs\torch241_cu124\python.exe")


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
            f"# TC-IT-08 执行报告（API/算法集成） {RUN_TS}",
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


class StubState:
    def __init__(self):
        self.lock = threading.Lock()
        self.config_requests = 0
        self.heartbeats = []
        self.events = []
        self.other_requests = []


def _make_handler(state: StubState):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # noqa: A003
            return

        def _send_json(self, payload, status=200):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # noqa: N802
            path = urlparse(self.path).path
            if path == "/api/v1/infer/health":
                self._send_json({"code": 0, "message": "ok", "data": {"status": "up"}})
                return
            if path == "/api/v1/infer/config":
                with state.lock:
                    state.config_requests += 1
                # 模拟配置端点连接中断（不返回任何响应，直接关闭连接）
                self.close_connection = True
                try:
                    self.connection.close()
                except Exception:
                    pass
                return
            with state.lock:
                state.other_requests.append(("GET", path))
            self._send_json({"code": 40401, "message": "not found", "data": None}, status=404)

        def do_POST(self):  # noqa: N802
            path = urlparse(self.path).path
            length = int(self.headers.get("Content-Length", "0") or 0)
            body = self.rfile.read(length) if length > 0 else b""
            payload = {}
            if body:
                try:
                    payload = json.loads(body.decode("utf-8"))
                except Exception:
                    payload = {}
            if path == "/api/v1/infer/heartbeat":
                with state.lock:
                    state.heartbeats.append(payload.get("cameraCode"))
                self._send_json({"code": 0, "message": "ok", "data": None})
                return
            if path == "/api/v1/infer/events":
                with state.lock:
                    state.events.append(payload)
                self._send_json({"code": 0, "message": "ok", "data": {"eventId": 1, "eventNo": "STUB", "created": True}})
                return
            with state.lock:
                state.other_requests.append(("POST", path))
            self._send_json({"code": 40401, "message": "not found", "data": None}, status=404)

    return Handler


def test_TC_IT_08_config_sync_fallback():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-IT-08.py -q"
    server = None
    conn = None
    try:
        rec.check(
            "前置：算法环境 python 与 vision/config.yaml 存在",
            Path(VISION_PY).exists() and REPO_CONFIG.exists() and (ROOT / "vision" / "infer.py").exists(),
            f"VISION_PY={VISION_PY} REPO_CONFIG={REPO_CONFIG.exists()}",
        )
        if not Path(VISION_PY).exists():
            return

        repo_bytes_before = REPO_CONFIG.read_bytes()

        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM `event`")
            event_before = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM event_media")
            media_before = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM system_log")
            log_before = cur.fetchone()

        state = StubState()
        server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(state))
        stub_port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        config = yaml.safe_load(REPO_CONFIG.read_text(encoding="utf-8"))
        config["server"]["baseUrl"] = f"http://127.0.0.1:{stub_port}"
        enabled_codes = []
        for cam in config.get("cameras", []):
            cam["enabled"] = cam.get("code") == "CAM-02"
            if cam["enabled"]:
                enabled_codes.append(cam["code"])
        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        TEMP_CONFIG.write_text(
            yaml.safe_dump(config, sort_keys=False, allow_unicode=True), encoding="utf-8"
        )
        temp_bytes_before = TEMP_CONFIG.read_bytes()
        rec.note(
            "前置：本地桩与临时配置",
            f"- 桩地址：http://127.0.0.1:{stub_port}（health 200 / config 断连 / heartbeat 与 events 200）\n"
            f"- 临时配置：`{TEMP_CONFIG}`（仅 `{enabled_codes}` 启用，其余 5 路 enabled=false）\n"
            f"- 临时配置运行前字节数：{len(temp_bytes_before)}；仓库配置字节数：{len(repo_bytes_before)}\n"
            f"- 运行前库计数：event={event_before} / event_media={media_before} / system_log={log_before}",
        )
        rec.check(
            "前置：桩服务启动成功，临时配置已生成且仅 CAM-02 启用",
            stub_port > 0 and enabled_codes == ["CAM-02"] and len(temp_bytes_before) > 0,
            f"stub_port={stub_port} enabled={enabled_codes} temp_size={len(temp_bytes_before)}",
        )

        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        cmd = [VISION_PY, "vision/infer.py", "--once", "--config", str(TEMP_CONFIG)]
        t0 = time.monotonic()
        proc = subprocess.run(
            cmd,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
            env=env,
        )
        elapsed = round(time.monotonic() - t0, 2)
        combined_log = (proc.stdout or "") + "\n" + (proc.stderr or "")
        tail_log = combined_log[-3000:]
        temp_bytes_after = TEMP_CONFIG.read_bytes()
        repo_bytes_after = REPO_CONFIG.read_bytes()
        tmp_leftover = Path(str(TEMP_CONFIG) + ".tmp").exists()
        time.sleep(0.3)

        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM `event`")
            event_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM event_media")
            media_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM system_log")
            log_after = cur.fetchone()

        rec.note(
            "运行 vision/infer.py --once 结果",
            f"- 命令：`{' '.join(cmd)}`（耗时 {elapsed} 秒）\n"
            f"- 退出码：{proc.returncode}\n"
            f"- 临时配置运行后字节数：{len(temp_bytes_after)}（逐字节一致={temp_bytes_after == temp_bytes_before}）\n"
            f"- 仓库配置运行后字节数：{len(repo_bytes_after)}（逐字节一致={repo_bytes_after == repo_bytes_before}）\n"
            f"- `.tmp` 残留：{tmp_leftover}\n"
            f"- 桩收到：config 请求 {state.config_requests} 次 / heartbeat={state.heartbeats} / events={len(state.events)} 条 / other={state.other_requests}\n"
            f"- 日志尾部：\n```\n{tail_log}\n```",
        )

        rec.check("① 算法进程退出码为 0", proc.returncode == 0, f"rc={proc.returncode}")
        rec.check(
            "② 临时配置文件内容与运行前逐字节一致（保留原 YAML），无 .tmp 残留",
            temp_bytes_after == temp_bytes_before and not tmp_leftover,
            f"same={temp_bytes_after == temp_bytes_before} tmp_leftover={tmp_leftover}",
        )
        rec.check(
            "③ 日志含中文「配置同步失败」与「继续使用本地配置」，且不含「配置同步成功」",
            "配置同步失败" in combined_log
            and "继续使用本地配置" in combined_log
            and "配置同步成功" not in combined_log,
            f"has_fail={'配置同步失败' in combined_log} has_keep={'继续使用本地配置' in combined_log} has_success={'配置同步成功' in combined_log}",
        )
        rec.check(
            "④ 桩至少收到 1 次 GET /infer/config 请求，且收到 CAM-02 的 --once 心跳",
            state.config_requests >= 1 and "CAM-02" in state.heartbeats,
            f"config_requests={state.config_requests} heartbeats={state.heartbeats}",
        )
        rec.check(
            "⑤ 仓库 vision/config.yaml 内容与运行前逐字节一致",
            repo_bytes_after == repo_bytes_before,
            f"same={repo_bytes_after == repo_bytes_before}",
        )
        rec.check(
            "⑥ 运行前后 event / event_media / system_log 总数与最大 id 不变",
            event_after == event_before and media_after == media_before and log_after == log_before,
            f"event={event_before}->{event_after} media={media_before}->{media_after} log={log_before}->{log_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if server is not None:
            try:
                server.shutdown()
                server.server_close()
            except Exception:
                pass
        if conn is not None:
            conn.close()
        for p in (TEMP_CONFIG, Path(str(TEMP_CONFIG) + ".tmp")):
            try:
                if p.exists():
                    p.unlink()
            except Exception:
                pass
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-IT-08(API/算法集成) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
