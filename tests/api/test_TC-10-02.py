r"""TC-10-02 姓名为空（API）：admin 提交空姓名或全空白姓名新增人员，
均返回 400/40001「参数校验失败：姓名不能为空」，不落库、不写日志。

断言来源：openspec/specs/account-management/spec.md「人员新增与修改 / 人员字段非法与区域不存在」、
docs/course/测试用例表.md TC-10-02。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-10-02.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-10-02_{RUN_TS}.md"
MSG = "参数校验失败：姓名不能为空"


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
            f"# TC-10-02 执行报告（API） {RUN_TS}",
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


def test_TC_10_02_staff_empty_name():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-10-02.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM staff")
            staff_count_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM staff")
            max_staff_before = cur.fetchone()["m"]
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_before = cur.fetchone()["m"]

        admin_resp = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        admin_json = admin_resp.json() if admin_resp.content else {}
        admin_token = (admin_json.get("data") or {}).get("token") or ""
        headers = {"Authorization": f"Bearer {admin_token}"}
        rec.note(
            "前置：admin 登录与基线计数",
            f"- admin 登录 HTTP {admin_resp.status_code} / code={admin_json.get('code')} / token 非空={bool(admin_token)}\n"
            f"- staff 总数/最大 id：{staff_count_before}/{max_staff_before}；system_log 总数/最大 id：{log_count_before}/{log_max_before}",
        )
        rec.check(
            "前置：admin 登录成功，baseline staff 9 人",
            admin_resp.status_code == 200
            and admin_json.get("code") == 0
            and len(admin_token) > 0
            and staff_count_before == 9,
            f"status={admin_resp.status_code} staff={staff_count_before}",
        )

        cases = [
            ("① name=''", ""),
            ("② name='   '", "   "),
        ]
        for tag, name_value in cases:
            body = {"name": name_value, "phone": "13700000009", "areaId": 2}
            resp = client.post("/staff", json=body, headers=headers)
            resp_json = resp.json() if resp.content else {}
            rec.note(
                f"{tag} POST /api/v1/staff",
                f"- 请求 body：`{json.dumps(body, ensure_ascii=False)}`\n"
                f"- 响应：HTTP {resp.status_code}\n```json\n{json.dumps(resp_json, ensure_ascii=False, indent=2)}\n```",
            )
            rec.check(
                f"{tag} 返回 HTTP 400 / code=40001 / message='{MSG}' / data=null",
                resp.status_code == 400
                and resp_json.get("code") == 40001
                and resp_json.get("message") == MSG
                and resp_json.get("data") is None,
                f"status={resp.status_code} body={resp.text[:400]}",
            )

        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM staff")
            staff_count_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM staff")
            max_staff_after = cur.fetchone()["m"]
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_after = cur.fetchone()["m"]
        rec.note(
            "数据库前后对比",
            f"- staff 总数/最大 id：{staff_count_before}/{max_staff_before} -> {staff_count_after}/{max_staff_after}\n"
            f"- system_log 总数/最大 id：{log_count_before}/{log_max_before} -> {log_count_after}/{log_max_after}",
        )
        rec.check(
            "DB：staff 总数与最大 id 不变",
            staff_count_after == staff_count_before and max_staff_after == max_staff_before,
            f"count={staff_count_before}->{staff_count_after} max={max_staff_before}->{max_staff_after}",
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

    assert rec.failed == 0, f"TC-10-02(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
