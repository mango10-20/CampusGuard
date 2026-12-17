r"""TC-13-03 启停不改在线状态（API）：对在线摄像头切换 enabled，
只改 enabled，status 与 lastHeartbeat 不变，写 2 条 camera.toggle 日志。

断言来源：openspec/specs/camera-config/spec.md「摄像头分析启停 / 停用分析与恢复」、
docs/course/测试用例表.md TC-13-03。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-13-03.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-13-03_{RUN_TS}.md"
CAMERA_ID = 2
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
            f"# TC-13-03 执行报告（API） {RUN_TS}",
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


def _cam_fields(row):
    return {k: row.get(k) for k in ("code", "name", "area_id", "scene", "source_type", "source_path", "detect_path", "fps_original")}


def test_TC_13_03_toggle_keeps_online_status():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-13-03.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    snapshot = None
    log_max_before = 0
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute(f"SELECT {SNAPSHOT_COLS} FROM camera WHERE id=%s", (CAMERA_ID,))
            snapshot = cur.fetchone()
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_before = cur.fetchone()["m"]
            # 置为在线：status=1 且 last_heartbeat 为当前时间（避免被 90s 超时扫描回落）
            cur.execute(
                "UPDATE camera SET status=1, last_heartbeat=NOW() WHERE id=%s",
                (CAMERA_ID,),
            )
            cur.execute(f"SELECT {SNAPSHOT_COLS} FROM camera WHERE id=%s", (CAMERA_ID,))
            online_row = cur.fetchone()

        admin_resp = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        admin_json = admin_resp.json() if admin_resp.content else {}
        admin_token = (admin_json.get("data") or {}).get("token") or ""
        headers = {"Authorization": f"Bearer {admin_token}"}
        rec.note(
            "前置：admin 登录与在线状态准备",
            f"- admin 登录 HTTP {admin_resp.status_code} / code={admin_json.get('code')} / token 非空={bool(admin_token)}\n"
            f"- CAM-02 基线快照：`{snapshot}`\n"
            f"- SQL 置在线后：`{online_row}`；system_log 最大 id：{log_max_before}",
        )
        rec.check(
            "前置：admin 登录成功；CAM-02（id=2）已置在线 status=1、last_heartbeat 非空、enabled=1",
            admin_resp.status_code == 200
            and admin_json.get("code") == 0
            and len(admin_token) > 0
            and online_row is not None
            and online_row["code"] == "CAM-02"
            and online_row["status"] == 1
            and online_row["last_heartbeat"] is not None
            and online_row["enabled"] == 1,
            f"status={admin_resp.status_code} online_row={online_row}",
        )

        # 切换前通过列表接口取 lastHeartbeat ISO 基准
        cam_before_resp = client.get("/cameras", headers=headers)
        cam_before_json = cam_before_resp.json() if cam_before_resp.content else {}
        cam_before = next((c for c in (cam_before_json.get("data") or []) if c.get("id") == CAMERA_ID), None)
        hb_before = cam_before.get("lastHeartbeat") if cam_before else None
        rec.note(
            "切换前 GET /api/v1/cameras 中 CAM-02",
            f"- HTTP {cam_before_resp.status_code} / code={cam_before_json.get('code')}\n"
            f"- `{json.dumps(cam_before, ensure_ascii=False, default=str)}`",
        )
        rec.check(
            "切换前列表 CAM-02：status=1、enabled=1、lastHeartbeat 非空",
            cam_before_resp.status_code == 200
            and cam_before is not None
            and cam_before.get("status") == 1
            and cam_before.get("enabled") == 1
            and isinstance(hb_before, str)
            and len(hb_before) > 0,
            f"cam_before={cam_before}",
        )

        # ---- ① enabled=0 ----
        off_resp = client.patch(f"/cameras/{CAMERA_ID}/status", json={"enabled": 0}, headers=headers)
        off_json = off_resp.json() if off_resp.content else {}
        off_data = off_json.get("data") or {}
        rec.note(
            "① PATCH /api/v1/cameras/2/status body {'enabled': 0}",
            f"- 响应：HTTP {off_resp.status_code}\n```json\n{json.dumps(off_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "① 停用分析：HTTP 200 / code=0 / message='ok' / data.id=2 / data.enabled=0 / data.status=1 / data.lastHeartbeat == 切换前",
            off_resp.status_code == 200
            and off_json.get("code") == 0
            and off_json.get("message") == "ok"
            and off_data.get("id") == CAMERA_ID
            and off_data.get("enabled") == 0
            and off_data.get("status") == 1
            and off_data.get("lastHeartbeat") == hb_before,
            f"status={off_resp.status_code} data={off_data} hb_before={hb_before}",
        )
        with conn.cursor() as cur:
            cur.execute(f"SELECT {SNAPSHOT_COLS} FROM camera WHERE id=%s", (CAMERA_ID,))
            row_off = cur.fetchone()
        rec.check(
            "① DB：enabled=0、status=1、last_heartbeat 精确等于置在线时刻",
            row_off["enabled"] == 0
            and row_off["status"] == 1
            and row_off["last_heartbeat"] == online_row["last_heartbeat"],
            f"row_off={row_off} online={online_row}",
        )

        # ---- ② enabled=1 ----
        on_resp = client.patch(f"/cameras/{CAMERA_ID}/status", json={"enabled": 1}, headers=headers)
        on_json = on_resp.json() if on_resp.content else {}
        on_data = on_json.get("data") or {}
        rec.note(
            "② PATCH /api/v1/cameras/2/status body {'enabled': 1}",
            f"- 响应：HTTP {on_resp.status_code}\n```json\n{json.dumps(on_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "② 恢复分析：HTTP 200 / code=0 / data.enabled=1 / data.status=1 / data.lastHeartbeat == 切换前",
            on_resp.status_code == 200
            and on_json.get("code") == 0
            and on_data.get("enabled") == 1
            and on_data.get("status") == 1
            and on_data.get("lastHeartbeat") == hb_before,
            f"status={on_resp.status_code} data={on_data} hb_before={hb_before}",
        )
        with conn.cursor() as cur:
            cur.execute(f"SELECT {SNAPSHOT_COLS} FROM camera WHERE id=%s", (CAMERA_ID,))
            row_on = cur.fetchone()
            cur.execute(
                "SELECT id, user_id, module, action, target_type, target_id, success, detail "
                "FROM system_log WHERE module='camera' AND action='camera.toggle' AND target_id=%s AND id > %s ORDER BY id",
                (str(CAMERA_ID), log_max_before),
            )
            log_rows = cur.fetchall()
        parsed = []
        for r in log_rows:
            try:
                parsed.append(json.loads(r["detail"]) if r["detail"] else None)
            except Exception:
                parsed.append(r["detail"])
        rec.note(
            "② 数据库记录：camera 行与 system_log",
            f"- camera 行：`{row_on}`\n"
            f"- 日志行：`{json.dumps(log_rows, ensure_ascii=False, default=str)}`\n"
            f"- detail 解析：`{parsed}`",
        )
        rec.check(
            "DB：恢复后 enabled=1、status=1、last_heartbeat 精确不变；档案字段与快照一致",
            row_on["enabled"] == 1
            and row_on["status"] == 1
            and row_on["last_heartbeat"] == online_row["last_heartbeat"]
            and _cam_fields(row_on) == _cam_fields(snapshot),
            f"row_on={row_on} snapshot={snapshot}",
        )
        rec.check(
            "DB：system_log 新增 2 行 camera.toggle（module=camera/user_id=1/target_type=camera/target_id='2'/success=1）",
            len(log_rows) == 2
            and all(
                r["module"] == "camera"
                and r["action"] == "camera.toggle"
                and r["user_id"] == 1
                and r["target_type"] == "camera"
                and r["target_id"] == str(CAMERA_ID)
                and r["success"] == 1
                for r in log_rows
            ),
            f"logs={log_rows}",
        )
        rec.check(
            "DB：2 条 detail 解析均含 code='CAM-02'，enabled 依次为 0 / 1",
            len(parsed) == 2
            and isinstance(parsed[0], dict)
            and parsed[0].get("code") == "CAM-02"
            and parsed[0].get("enabled") == 0
            and isinstance(parsed[1], dict)
            and parsed[1].get("code") == "CAM-02"
            and parsed[1].get("enabled") == 1,
            f"parsed={parsed}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            try:
                with conn.cursor() as cur:
                    if snapshot is not None:
                        cur.execute(
                            "UPDATE camera SET enabled=%s, status=%s, last_heartbeat=%s WHERE id=%s",
                            (snapshot["enabled"], snapshot["status"], snapshot["last_heartbeat"], CAMERA_ID),
                        )
                    cur.execute(
                        "DELETE FROM system_log WHERE module='camera' AND action='camera.toggle' AND target_id=%s AND id > %s",
                        (str(CAMERA_ID), log_max_before),
                    )
                    cur.execute("SELECT enabled, status, last_heartbeat FROM camera WHERE id=%s", (CAMERA_ID,))
                    cam_cleanup = cur.fetchone()
                rec.check(
                    "收尾：恢复 CAM-02 基线状态并清理本次 camera.toggle 日志",
                    snapshot is not None
                    and cam_cleanup["enabled"] == snapshot["enabled"]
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

    assert rec.failed == 0, f"TC-13-03(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
