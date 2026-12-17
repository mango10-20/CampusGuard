r"""TC-13-05 超时回落离线（API）：把 CAM-01 心跳时间改为 90 秒前并等待扫描周期，
status 回落 0，last_heartbeat 保持不变，列表显示离线，不写日志与事件。

断言来源：openspec/specs/camera-heartbeat/spec.md「心跳写入与超时回落 / 超时后回落离线」、
docs/course/测试用例表.md TC-13-05。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-13-05.py -q
"""

from __future__ import annotations

import json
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
REPORT_PATH = REPORT_DIR / f"run_TC-13-05_{RUN_TS}.md"
CAMERA_ID = 1
CAMERA_CODE = "CAM-01"
MAX_WAIT_SEC = 30.0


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
            f"# TC-13-05 执行报告（API） {RUN_TS}",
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


def test_TC_13_05_heartbeat_timeout_offline():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-13-05.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    snapshot = None
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, code, enabled, status, last_heartbeat FROM camera WHERE id=%s",
                (CAMERA_ID,),
            )
            snapshot = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM system_log")
            log_before = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM `event`")
            event_before = cur.fetchone()
            cur.execute(
                "UPDATE camera SET status=1, last_heartbeat = NOW() - INTERVAL 90 SECOND WHERE id=%s",
                (CAMERA_ID,),
            )
            cur.execute("SELECT status, last_heartbeat FROM camera WHERE id=%s", (CAMERA_ID,))
            old_row = cur.fetchone()

        admin_resp = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        admin_json = admin_resp.json() if admin_resp.content else {}
        admin_token = (admin_json.get("data") or {}).get("token") or ""
        headers = {"Authorization": f"Bearer {admin_token}"}
        rec.note(
            "前置：admin 登录与心跳时间改写",
            f"- admin 登录 HTTP {admin_resp.status_code} / code={admin_json.get('code')} / token 非空={bool(admin_token)}\n"
            f"- CAM-01 快照：`{snapshot}`\n"
            f"- SQL 置 status=1、last_heartbeat=NOW()-90s 后：`{old_row}`\n"
            f"- event 总数/最大 id：{event_before['c']}/{event_before['m']}；system_log 总数/最大 id：{log_before['c']}/{log_before['m']}",
        )
        rec.check(
            "前置：admin 登录成功；CAM-01 enabled=1 且已置 status=1、last_heartbeat 为 90 秒前",
            admin_resp.status_code == 200
            and admin_json.get("code") == 0
            and len(admin_token) > 0
            and old_row is not None
            and old_row["status"] == 1
            and old_row["last_heartbeat"] is not None,
            f"status={admin_resp.status_code} old_row={old_row}",
        )

        # 修改后立即通过列表接口取 lastHeartbeat 基准
        cam_before_resp = client.get("/cameras", headers=headers)
        cam_before_json = cam_before_resp.json() if cam_before_resp.content else {}
        cam_before = next((c for c in (cam_before_json.get("data") or []) if c.get("id") == CAMERA_ID), None)
        hb_iso = cam_before.get("lastHeartbeat") if cam_before else None
        rec.note(
            "改写后立即 GET /api/v1/cameras",
            f"- HTTP {cam_before_resp.status_code} / CAM-01：`{json.dumps(cam_before, ensure_ascii=False, default=str)}`",
        )
        rec.check(
            "改写后列表 CAM-01 lastHeartbeat 非空（离线判定前基准）",
            cam_before_resp.status_code == 200
            and cam_before is not None
            and isinstance(hb_iso, str)
            and len(hb_iso) > 0,
            f"cam_before={cam_before}",
        )

        # ---- 等待扫描周期，轮询 camera.status ----
        t0 = time.monotonic()
        final_row = None
        polls = 0
        while time.monotonic() - t0 <= MAX_WAIT_SEC:
            polls += 1
            with conn.cursor() as cur:
                cur.execute("SELECT status, last_heartbeat, enabled FROM camera WHERE id=%s", (CAMERA_ID,))
                final_row = cur.fetchone()
            if final_row["status"] == 0:
                break
            time.sleep(1.0)
        elapsed = round(time.monotonic() - t0, 2)
        rec.note(
            "等待扫描周期轮询 camera.status",
            f"- 轮询 {polls} 次 / 耗时 {elapsed} 秒 / 最终行 `{final_row}` / 旧 last_heartbeat `{old_row['last_heartbeat']}`",
        )
        rec.check(
            f"扫描后 status 回落 0（在 {int(MAX_WAIT_SEC)} 秒内），last_heartbeat 精确保持旧值，enabled=1",
            final_row is not None
            and final_row["status"] == 0
            and final_row["last_heartbeat"] == old_row["last_heartbeat"]
            and final_row["enabled"] == 1,
            f"elapsed={elapsed} final_row={final_row} old={old_row}",
        )

        # ---- 列表接口（离线显示） ----
        cam_after_resp = client.get("/cameras", headers=headers)
        cam_after_json = cam_after_resp.json() if cam_after_resp.content else {}
        cam_after = next((c for c in (cam_after_json.get("data") or []) if c.get("id") == CAMERA_ID), None)
        rec.note(
            "离线后 GET /api/v1/cameras",
            f"- HTTP {cam_after_resp.status_code} / code={cam_after_json.get('code')} / CAM-01：`{json.dumps(cam_after, ensure_ascii=False, default=str)}`",
        )
        rec.check(
            "GET /cameras：HTTP 200 / code=0 / CAM-01 status=0 且 lastHeartbeat 等于旧心跳 ISO",
            cam_after_resp.status_code == 200
            and cam_after_json.get("code") == 0
            and cam_after is not None
            and cam_after.get("status") == 0
            and cam_after.get("lastHeartbeat") == hb_iso,
            f"status={cam_after_resp.status_code} cam_after={cam_after} hb_iso={hb_iso}",
        )

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute("SELECT status, last_heartbeat, enabled FROM camera WHERE id=%s", (CAMERA_ID,))
            db_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM system_log")
            log_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM `event`")
            event_after = cur.fetchone()
        rec.note(
            "数据库计数对比",
            f"- system_log 总数/最大 id：{log_before['c']}/{log_before['m']} -> {log_after['c']}/{log_after['m']}\n"
            f"- event 总数/最大 id：{event_before['c']}/{event_before['m']} -> {event_after['c']}/{event_after['m']}",
        )
        rec.check(
            "DB：camera status=0、last_heartbeat 仍为旧值、enabled=1",
            db_after["status"] == 0
            and db_after["last_heartbeat"] == old_row["last_heartbeat"]
            and db_after["enabled"] == 1,
            f"db_after={db_after} old={old_row}",
        )
        rec.check(
            "DB：system_log 与 event 总数及最大 id 不变（超时扫描不写日志）",
            log_after == log_before and event_after == event_before,
            f"log={log_before}->{log_after} event={event_before}->{event_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            try:
                with conn.cursor() as cur:
                    if snapshot is not None:
                        cur.execute(
                            "UPDATE camera SET status=%s, last_heartbeat=%s WHERE id=%s",
                            (snapshot["status"], snapshot["last_heartbeat"], CAMERA_ID),
                        )
                    cur.execute("SELECT status, last_heartbeat FROM camera WHERE id=%s", (CAMERA_ID,))
                    cam_cleanup = cur.fetchone()
                rec.check(
                    "收尾：恢复 CAM-01 基线在线状态（status=0、last_heartbeat=NULL）",
                    snapshot is not None
                    and cam_cleanup["status"] == snapshot["status"]
                    and cam_cleanup["last_heartbeat"] == snapshot["last_heartbeat"],
                    f"cleanup={cam_cleanup} snapshot={snapshot}",
                )
            except Exception:
                pass
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-13-05(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
