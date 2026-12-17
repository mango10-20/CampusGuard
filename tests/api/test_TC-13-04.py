r"""TC-13-04 心跳更新在线（API）：算法携带 X-Internal-Token 上报合法心跳，
CAM-01 status=1、lastHeartbeat 为当前时间，摄像头列表显示在线，不写日志与事件。

断言来源：openspec/specs/camera-heartbeat/spec.md「心跳端点与参数校验 / 合法心跳更新在线状态」、
「心跳写入与超时回落 / 心跳只改在线字段、重复心跳幂等」、docs/course/测试用例表.md TC-13-04。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-13-04.py -q
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx
import pymysql

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://127.0.0.1:8000/api/v1"
REPORT_DIR = ROOT / "tests" / "reports"
RUN_TS = datetime.now().strftime("%Y%m%d_%H%M%S")
REPORT_PATH = REPORT_DIR / f"run_TC-13-04_{RUN_TS}.md"
CAMERA_ID = 1
CAMERA_CODE = "CAM-01"
DEFAULT_TOKEN = "campusguard-internal-dev-token"
SNAPSHOT_COLS = (
    "id, code, name, area_id, scene, source_type, source_path, detect_path, "
    "fps_original, status, last_heartbeat, thumb_path, enabled"
)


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
    env_file = ROOT / "server" / ".env"
    token = ""
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("INTERNAL_TOKEN="):
                token = line.split("=", 1)[1].strip().strip('"').strip("'")
                break
    return token or DEFAULT_TOKEN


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
            f"# TC-13-04 执行报告（API） {RUN_TS}",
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


def _parse_iso(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _cam_fields(row):
    return {k: row.get(k) for k in ("code", "name", "area_id", "scene", "source_type", "source_path", "detect_path", "fps_original")}


def test_TC_13_04_heartbeat_updates_online():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-13-04.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    snapshot = None
    try:
        token = _internal_token()
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute(f"SELECT {SNAPSHOT_COLS} FROM camera WHERE id=%s", (CAMERA_ID,))
            snapshot = cur.fetchone()
            cur.execute(
                "UPDATE camera SET status=0, last_heartbeat=NULL WHERE id=%s",
                (CAMERA_ID,),
            )
            cur.execute(f"SELECT {SNAPSHOT_COLS} FROM camera WHERE id=%s", (CAMERA_ID,))
            cam_before = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM system_log")
            log_before = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM `event`")
            event_before = cur.fetchone()

        admin_resp = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        admin_json = admin_resp.json() if admin_resp.content else {}
        admin_token = (admin_json.get("data") or {}).get("token") or ""
        admin_headers = {"Authorization": f"Bearer {admin_token}"}
        rec.note(
            "前置：admin 登录与基线计数",
            f"- admin 登录 HTTP {admin_resp.status_code} / code={admin_json.get('code')} / token 非空={bool(admin_token)}\n"
            f"- CAM-01 快照：`{snapshot}`；置离线后：`{cam_before}`\n"
            f"- system_log 总数/最大 id：{log_before['c']}/{log_before['m']}；event 总数/最大 id：{event_before['c']}/{event_before['m']}",
        )
        rec.check(
            "前置：admin 登录成功；CAM-01 置为 status=0、last_heartbeat=NULL、enabled=1",
            admin_resp.status_code == 200
            and admin_json.get("code") == 0
            and len(admin_token) > 0
            and cam_before is not None
            and cam_before["code"] == CAMERA_CODE
            and cam_before["status"] == 0
            and cam_before["last_heartbeat"] is None
            and cam_before["enabled"] == 1,
            f"status={admin_resp.status_code} cam_before={cam_before}",
        )

        internal_headers = {"X-Internal-Token": token}
        call_time = datetime.now().astimezone()

        # ---- ① 第一次心跳 ----
        hb1_resp = client.post("/infer/heartbeat", json={"cameraCode": CAMERA_CODE}, headers=internal_headers)
        hb1_json = hb1_resp.json() if hb1_resp.content else {}
        hb1_data = hb1_json.get("data") or {}
        hb1_iso = hb1_data.get("lastHeartbeat")
        hb1_dt = _parse_iso(hb1_iso) if isinstance(hb1_iso, str) else None
        rec.note(
            "① POST /api/v1/infer/heartbeat 第一次",
            f"- 响应：HTTP {hb1_resp.status_code}\n```json\n{json.dumps(hb1_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "① HTTP 200 / code=0 / message='ok' / cameraCode='CAM-01' / status=1 / lastHeartbeat 带时区且与当前时间差 ≤ 5 秒",
            hb1_resp.status_code == 200
            and hb1_json.get("code") == 0
            and hb1_json.get("message") == "ok"
            and hb1_data.get("cameraCode") == CAMERA_CODE
            and hb1_data.get("status") == 1
            and hb1_dt is not None
            and hb1_dt.tzinfo is not None
            and hb1_dt.utcoffset() is not None
            and abs((hb1_dt - call_time).total_seconds()) <= 5.0,
            f"status={hb1_resp.status_code} data={hb1_data} call_time={call_time.isoformat()}",
        )

        # ---- ② 第二次心跳（幂等） ----
        hb2_resp = client.post("/infer/heartbeat", json={"cameraCode": CAMERA_CODE}, headers=internal_headers)
        hb2_json = hb2_resp.json() if hb2_resp.content else {}
        hb2_data = hb2_json.get("data") or {}
        hb2_iso = hb2_data.get("lastHeartbeat")
        hb2_dt = _parse_iso(hb2_iso) if isinstance(hb2_iso, str) else None
        rec.note(
            "② POST /api/v1/infer/heartbeat 第二次（重复心跳）",
            f"- 响应：HTTP {hb2_resp.status_code}\n```json\n{json.dumps(hb2_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "② 重复心跳：HTTP 200 / code=0 / status=1 / lastHeartbeat 不早于第一次",
            hb2_resp.status_code == 200
            and hb2_json.get("code") == 0
            and hb2_data.get("status") == 1
            and hb2_dt is not None
            and hb1_dt is not None
            and hb2_dt >= hb1_dt,
            f"status={hb2_resp.status_code} data={hb2_data} hb1={hb1_iso}",
        )

        # ---- ③ 摄像头列表 ----
        cam_resp = client.get("/cameras", headers=admin_headers)
        cam_json = cam_resp.json() if cam_resp.content else {}
        cam_item = next((c for c in (cam_json.get("data") or []) if c.get("id") == CAMERA_ID), None)
        rec.note(
            "③ GET /api/v1/cameras（心跳后）",
            f"- HTTP {cam_resp.status_code} / code={cam_json.get('code')}\n"
            f"- CAM-01 项：`{json.dumps(cam_item, ensure_ascii=False, default=str)}`",
        )
        rec.check(
            "③ 列表 CAM-01：HTTP 200 / code=0 / status=1 / lastHeartbeat == 心跳返回最新值 / enabled=1",
            cam_resp.status_code == 200
            and cam_json.get("code") == 0
            and cam_item is not None
            and cam_item.get("status") == 1
            and cam_item.get("lastHeartbeat") == hb2_iso
            and cam_item.get("enabled") == 1,
            f"status={cam_resp.status_code} item={cam_item} hb2={hb2_iso}",
        )

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute(f"SELECT {SNAPSHOT_COLS} FROM camera WHERE id=%s", (CAMERA_ID,))
            cam_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM system_log")
            log_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM `event`")
            event_after = cur.fetchone()
        hb_now = datetime.now().astimezone()
        db_hb = cam_after["last_heartbeat"]
        db_hb_aware = db_hb.astimezone() if db_hb is not None else None
        rec.note(
            "数据库记录与计数",
            f"- camera 行：`{cam_after}`\n"
            f"- system_log 总数/最大 id：{log_before['c']}/{log_before['m']} -> {log_after['c']}/{log_after['m']}\n"
            f"- event 总数/最大 id：{event_before['c']}/{event_before['m']} -> {event_after['c']}/{event_after['m']}",
        )
        rec.check(
            "DB：camera id=1 status=1、last_heartbeat 非空且与当前时间差 ≤ 5 秒、enabled=1，档案字段不变",
            cam_after["status"] == 1
            and db_hb is not None
            and db_hb_aware is not None
            and abs((db_hb_aware - hb_now).total_seconds()) <= 5.0
            and cam_after["enabled"] == 1
            and _cam_fields(cam_after) == _cam_fields(cam_before),
            f"cam_after={cam_after} hb_now={hb_now.isoformat()}",
        )
        rec.check(
            "DB：system_log 与 event 总数及最大 id 不变（心跳不写日志/事件）",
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

    assert rec.failed == 0, f"TC-13-04(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
