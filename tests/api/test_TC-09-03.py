r"""TC-09-03 删除有摄像头的区域（API）：admin 删除区域 2（实验楼，下辖 CAM-02）
返回 409/40901，区域与摄像头保持原状，不写日志。

断言来源：openspec/specs/camera-config/spec.md「责任区域删除 / 区域下有摄像头时拒绝删除」、
docs/course/测试用例表.md TC-09-03。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-09-03.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-09-03_{RUN_TS}.md"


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
            f"# TC-09-03 执行报告（API） {RUN_TS}",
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


def test_TC_09_03_delete_area_with_camera():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-09-03.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM area")
            area_before = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM camera")
            camera_before = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_before = cur.fetchone()["m"]
            cur.execute("SELECT id, code, name, enabled FROM area WHERE id=2")
            area2_before = cur.fetchone()
            cur.execute("SELECT id, code, area_id, enabled, status FROM camera WHERE id=2")
            cam2_before = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM camera WHERE area_id=2")
            area2_cameras_before = cur.fetchone()["c"]

        admin_resp = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        admin_json = admin_resp.json() if admin_resp.content else {}
        admin_token = (admin_json.get("data") or {}).get("token") or ""
        headers = {"Authorization": f"Bearer {admin_token}"}
        rec.note(
            "前置：admin 登录与基线计数",
            f"- admin 登录 HTTP {admin_resp.status_code} / code={admin_json.get('code')} / token 非空={bool(admin_token)}\n"
            f"- 区域 2：`{area2_before}`；CAM-02：`{cam2_before}`；区域 2 下摄像头数：{area2_cameras_before}\n"
            f"- area 统计：`{area_before}`；camera 统计：`{camera_before}`；system_log 总数/最大 id：{log_count_before}/{log_max_before}",
        )
        rec.check(
            "前置：admin 登录成功；区域 2 为实验楼/AREA-LAB 且下辖 CAM-02（id=2，area_id=2）",
            admin_resp.status_code == 200
            and admin_json.get("code") == 0
            and len(admin_token) > 0
            and area2_before is not None
            and area2_before["code"] == "AREA-LAB"
            and area2_before["name"] == "实验楼"
            and cam2_before is not None
            and cam2_before["code"] == "CAM-02"
            and cam2_before["area_id"] == 2
            and area2_cameras_before == 1,
            f"status={admin_resp.status_code} area2={area2_before} cam2={cam2_before} cameras={area2_cameras_before}",
        )

        del_resp = client.delete("/areas/2", headers=headers)
        del_json = del_resp.json() if del_resp.content else {}
        rec.note(
            "DELETE /api/v1/areas/2",
            f"- 响应：HTTP {del_resp.status_code}\n```json\n{json.dumps(del_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "删除有摄像头区域：HTTP 409 / code=40901 / message='该区域下仍有摄像头，无法删除' / data=null",
            del_resp.status_code == 409
            and del_json.get("code") == 40901
            and del_json.get("message") == "该区域下仍有摄像头，无法删除"
            and "仍有摄像头" in (del_json.get("message") or "")
            and "无法删除" in (del_json.get("message") or "")
            and del_json.get("data") is None,
            f"status={del_resp.status_code} body={del_resp.text[:400]}",
        )

        list_resp = client.get("/areas", headers=headers)
        list_json = list_resp.json() if list_resp.content else {}
        items = list_json.get("data") or []
        area2_after_api = next((a for a in items if a.get("id") == 2), None)
        rec.note(
            "GET /api/v1/areas（删除被拒后）",
            f"- HTTP {list_resp.status_code} / code={list_json.get('code')} / 共 {len(items)} 项\n"
            f"- 区域 2 项：`{area2_after_api}`",
        )
        rec.check(
            "GET /areas 仍 6 项且含 id=2 区域（name='实验楼'、cameraCount=1）",
            list_resp.status_code == 200
            and list_json.get("code") == 0
            and len(items) == 6
            and area2_after_api is not None
            and area2_after_api.get("name") == "实验楼"
            and area2_after_api.get("cameraCount") == 1,
            f"len={len(items)} area2={area2_after_api}",
        )

        with conn.cursor() as cur:
            cur.execute("SELECT id, code, name, enabled FROM area WHERE id=2")
            area2_after = cur.fetchone()
            cur.execute("SELECT id, code, area_id, enabled, status FROM camera WHERE id=2")
            cam2_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM area")
            area_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM camera")
            camera_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_after = cur.fetchone()["m"]
        rec.note(
            "数据库前后对比",
            f"- 区域 2：`{area2_before}` -> `{area2_after}`；CAM-02：`{cam2_before}` -> `{cam2_after}`\n"
            f"- area 统计：`{area_before}` -> `{area_after}`；camera 统计：`{camera_before}` -> `{camera_after}`\n"
            f"- system_log 总数/最大 id：{log_count_before}/{log_max_before} -> {log_count_after}/{log_max_after}",
        )
        rec.check(
            "DB：区域 2 仍存在且 code='AREA-LAB'、name='实验楼'；CAM-02 area_id=2",
            area2_after is not None
            and area2_after["code"] == "AREA-LAB"
            and area2_after["name"] == "实验楼"
            and cam2_after is not None
            and cam2_after["area_id"] == 2,
            f"area2_after={area2_after} cam2_after={cam2_after}",
        )
        rec.check(
            "DB：area 与 camera 总数及最大 id 不变",
            area_after == area_before and camera_after == camera_before,
            f"area={area_before}->{area_after} camera={camera_before}->{camera_after}",
        )
        rec.check(
            "DB：system_log 总数与最大 id 不变（不写 area.delete 日志）",
            log_count_after == log_count_before and log_max_after == log_max_before,
            f"count={log_count_before}->{log_count_after} max={log_max_before}->{log_max_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-09-03(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
