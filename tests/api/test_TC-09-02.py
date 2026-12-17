r"""TC-09-02 区域编码重复（API）：admin 用已存在编码 AREA-LAB 新增区域
返回 409/40902，不落库、不写日志。

断言来源：openspec/specs/camera-config/spec.md「责任区域新增与修改 / 编码重复返回 40902」、
docs/course/测试用例表.md TC-09-02。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-09-02.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-09-02_{RUN_TS}.md"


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
            f"# TC-09-02 执行报告（API） {RUN_TS}",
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


def test_TC_09_02_area_code_duplicate():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-09-02.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM area")
            area_count_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM area")
            area_max_before = cur.fetchone()["m"]
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_before = cur.fetchone()["m"]
            cur.execute("SELECT id, code, name FROM area WHERE code='AREA-LAB'")
            lab_row = cur.fetchone()

        admin_resp = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        admin_json = admin_resp.json() if admin_resp.content else {}
        admin_token = (admin_json.get("data") or {}).get("token") or ""
        headers = {"Authorization": f"Bearer {admin_token}"}
        rec.note(
            "前置：admin 登录与基线计数",
            f"- admin 登录 HTTP {admin_resp.status_code} / code={admin_json.get('code')} / token 非空={bool(admin_token)}\n"
            f"- 区域 AREA-LAB：`{lab_row}`\n"
            f"- area 总数/最大 id：{area_count_before}/{area_max_before}；system_log 总数/最大 id：{log_count_before}/{log_max_before}",
        )
        rec.check(
            "前置：admin 登录成功，baseline 存在区域编码 AREA-LAB（id=2，name=实验楼）",
            admin_resp.status_code == 200
            and admin_json.get("code") == 0
            and len(admin_token) > 0
            and lab_row is not None
            and lab_row["id"] == 2
            and lab_row["name"] == "实验楼"
            and area_count_before == 6,
            f"status={admin_resp.status_code} lab_row={lab_row} count={area_count_before}",
        )

        create_body = {
            "code": "AREA-LAB",
            "name": "重复编码区域",
            "description": "重复",
            "enabled": 1,
        }
        resp = client.post("/areas", json=create_body, headers=headers)
        resp_json = resp.json() if resp.content else {}
        rec.note(
            "POST /api/v1/areas 使用已存在编码 AREA-LAB",
            f"- 请求 body：`{json.dumps(create_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp.status_code}\n```json\n{json.dumps(resp_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "编码重复：HTTP 409 / code=40902 / message='区域编码已存在' / data=null",
            resp.status_code == 409
            and resp_json.get("code") == 40902
            and resp_json.get("message") == "区域编码已存在"
            and resp_json.get("data") is None,
            f"status={resp.status_code} body={resp.text[:400]}",
        )

        list_resp = client.get("/areas", headers=headers)
        list_json = list_resp.json() if list_resp.content else {}
        items = list_json.get("data") or []
        rec.note(
            "GET /api/v1/areas（重复请求后）",
            f"- HTTP {list_resp.status_code} / code={list_json.get('code')} / 共 {len(items)} 项 / names={[a.get('name') for a in items]}",
        )
        rec.check(
            "GET /areas 仍 6 项且不含 name='重复编码区域'",
            list_resp.status_code == 200
            and list_json.get("code") == 0
            and len(items) == 6
            and all(a.get("name") != "重复编码区域" for a in items),
            f"len={len(items)} items={items}",
        )

        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM area")
            area_count_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM area")
            area_max_after = cur.fetchone()["m"]
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_after = cur.fetchone()["m"]
        rec.note(
            "数据库前后对比",
            f"- area 总数/最大 id：{area_count_before}/{area_max_before} -> {area_count_after}/{area_max_after}\n"
            f"- system_log 总数/最大 id：{log_count_before}/{log_max_before} -> {log_count_after}/{log_max_after}",
        )
        rec.check(
            "DB：area 总数与最大 id 不变",
            area_count_after == area_count_before and area_max_after == area_max_before,
            f"count={area_count_before}->{area_count_after} max={area_max_before}->{area_max_after}",
        )
        rec.check(
            "DB：system_log 总数与最大 id 不变（失败请求不写成功日志）",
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

    assert rec.failed == 0, f"TC-09-02(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
