r"""TC-07-05 停用当前账号（API）：admin 停用自己返回 409/40901，
账号未被停用、token 仍有效，不写日志。

断言来源：openspec/specs/account-management/spec.md「账号启用与停用 / 不能停用当前登录账号」、
docs/04-接口契约.md §3、docs/course/测试用例表.md TC-07-05。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-07-05.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-07-05_{RUN_TS}.md"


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
            f"# TC-07-05 执行报告（API） {RUN_TS}",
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


def test_TC_07_05_disable_self():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-07-05.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_before = cur.fetchone()["m"]
            cur.execute("SELECT COUNT(*) AS c FROM user")
            users_total_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM user")
            max_user_before = cur.fetchone()["m"]
            cur.execute("SELECT id, username, status, deleted_at FROM user WHERE id=1")
            admin_before = cur.fetchone()

        admin_resp = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        admin_json = admin_resp.json() if admin_resp.content else {}
        admin_token = (admin_json.get("data") or {}).get("token") or ""
        rec.note(
            "前置：admin 登录与基线计数",
            f"- admin 登录 HTTP {admin_resp.status_code} / code={admin_json.get('code')} / token 非空={bool(admin_token)}\n"
            f"- admin（id=1）：`{admin_before}`\n"
            f"- user 总数：{users_total_before}，最大 id：{max_user_before}\n"
            f"- system_log 总数/最大 id：{log_count_before}/{log_max_before}",
        )
        rec.check(
            "前置：admin 登录成功，baseline 中 admin 为 status=1、deleted_at IS NULL",
            admin_resp.status_code == 200
            and admin_json.get("code") == 0
            and len(admin_token) > 0
            and admin_before is not None
            and admin_before["status"] == 1
            and admin_before["deleted_at"] is None,
            f"status={admin_resp.status_code} admin_before={admin_before}",
        )
        headers = {"Authorization": f"Bearer {admin_token}"}

        # ---- PATCH /users/1/status {"status":0} ----
        status_resp = client.patch("/users/1/status", json={"status": 0}, headers=headers)
        status_json = status_resp.json() if status_resp.content else {}
        rec.note(
            "PATCH /api/v1/users/1/status body {'status': 0}",
            f"- 响应：HTTP {status_resp.status_code}\n```json\n{json.dumps(status_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "停用当前登录账号：HTTP 409 / code=40901 / message='不能停用当前登录账号' / data=null",
            status_resp.status_code == 409
            and status_json.get("code") == 40901
            and status_json.get("message") == "不能停用当前登录账号"
            and status_json.get("data") is None,
            f"status={status_resp.status_code} body={status_resp.text[:400]}",
        )

        # ---- 同一 token 请求 /auth/me ----
        me_resp = client.get("/auth/me", headers=headers)
        me_json = me_resp.json() if me_resp.content else {}
        me_user = (me_json.get("data") or {}).get("user") or {}
        rec.note(
            "GET /api/v1/auth/me（同一 token）",
            f"- 响应：HTTP {me_resp.status_code}\n```json\n{json.dumps(me_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "同一 token 请求 /auth/me：HTTP 200 / code=0 / username='admin' / roles 含 'admin'",
            me_resp.status_code == 200
            and me_json.get("code") == 0
            and me_user.get("username") == "admin"
            and isinstance(me_user.get("roles"), list)
            and "admin" in me_user.get("roles"),
            f"status={me_resp.status_code} body={me_resp.text[:400]}",
        )

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute("SELECT id, username, status, deleted_at FROM user WHERE id=1")
            admin_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM user")
            users_total_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM user")
            max_user_after = cur.fetchone()["m"]
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_after = cur.fetchone()["m"]
            cur.execute(
                "SELECT COUNT(*) AS c FROM system_log WHERE action='user.status' AND target_id='1' AND id > %s",
                (log_max_before,),
            )
            new_status_log = cur.fetchone()["c"]
        rec.note(
            "数据库计数前后对比",
            f"- admin 前后：`{admin_before}` -> `{admin_after}`\n"
            f"- user 总数/最大 id：{users_total_before}/{max_user_before} -> {users_total_after}/{max_user_after}\n"
            f"- system_log 总数/最大 id：{log_count_before}/{log_max_before} -> {log_count_after}/{log_max_after}\n"
            f"- 新增 target_id='1' 的 user.status 日志数：{new_status_log}",
        )
        rec.check(
            "DB：admin 仍 status=1、deleted_at IS NULL",
            admin_after is not None
            and admin_after["status"] == 1
            and admin_after["deleted_at"] is None,
            f"admin_after={admin_after}",
        )
        rec.check(
            "DB：user 总数与最大 id 不变",
            users_total_after == users_total_before and max_user_after == max_user_before,
            f"total={users_total_before}->{users_total_after} max={max_user_before}->{max_user_after}",
        )
        rec.check(
            "DB：system_log 总数与最大 id 不变（不新增 user.status 日志）",
            log_count_after == log_count_before
            and log_max_after == log_max_before
            and new_status_log == 0,
            f"count={log_count_before}->{log_count_after} max={log_max_before}->{log_max_after} new_status_log={new_status_log}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-07-05(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
