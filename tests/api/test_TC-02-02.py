r"""TC-02-02 原密码错误（API 部分）：错误旧密码返回 400/40001「参数校验失败：旧密码不正确」，
密码哈希不变、不写日志、原密码仍可登录。

断言来源：openspec/specs/user-auth/spec.md「修改自己的密码 / 旧密码错误被拒绝」、
docs/course/测试用例表.md TC-02-02。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-02-02.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-02-02_{RUN_TS}.md"
WRONG_OLD = "Wrong@12345"
NEW_PASSWORD = "ValidPass@123"
EXPECTED_MSG = "参数校验失败：旧密码不正确"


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
            f"# TC-02-02 执行报告（API） {RUN_TS}",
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


def test_TC_02_02_wrong_old_password_api():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-02-02.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT id, username, password_hash, must_change_pwd, status, deleted_at FROM user WHERE id=1")
            admin_before = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_before = cur.fetchone()["m"]

        login_body = {"username": "admin", "password": "Admin@123"}
        login_resp = client.post("/auth/login", json=login_body)
        login_json = login_resp.json() if login_resp.content else {}
        token = (login_json.get("data") or {}).get("token") or ""
        rec.note(
            "前置：admin 登录与基线",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(login_body)}`\n"
            f"- 响应：HTTP {login_resp.status_code} / code={login_json.get('code')} / token 非空={bool(token)}\n"
            f"- admin 行：`id={admin_before['id']}`, `must_change_pwd={admin_before['must_change_pwd']}`, `status={admin_before['status']}`, `deleted_at={admin_before['deleted_at']}`\n"
            f"- system_log 总数：{log_count_before}，最大 id：{log_max_before}",
        )
        rec.check(
            "前置：admin 登录成功、启用未删除、must_change_pwd==0",
            login_resp.status_code == 200
            and login_json.get("code") == 0
            and len(token) > 0
            and admin_before is not None
            and admin_before["status"] == 1
            and admin_before["deleted_at"] is None
            and admin_before["must_change_pwd"] == 0,
            f"status={login_resp.status_code} admin={admin_before}",
        )

        # ---- 错误旧密码改密 ----
        pwd_body = {"oldPassword": WRONG_OLD, "newPassword": NEW_PASSWORD}
        pwd_resp = client.post(
            "/auth/password", json=pwd_body, headers={"Authorization": f"Bearer {token}"}
        )
        pwd_json = pwd_resp.json() if pwd_resp.content else {}
        rec.note(
            "① 错误旧密码请求 POST /auth/password",
            f"- 请求：`POST {BASE}/auth/password` body=`{json.dumps(pwd_body)}`\n"
            f"- 响应：HTTP {pwd_resp.status_code}\n```json\n{json.dumps(pwd_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "① HTTP 400",
            pwd_resp.status_code == 400,
            f"status={pwd_resp.status_code} body={pwd_resp.text[:400]}",
        )
        rec.check(
            "① code == 40001",
            pwd_json.get("code") == 40001,
            f"code={pwd_json.get('code')}",
        )
        rec.check(
            "① message == '参数校验失败：旧密码不正确'（含「旧密码不正确」）",
            pwd_json.get("message") == EXPECTED_MSG and "旧密码不正确" in str(pwd_json.get("message")),
            f"message={pwd_json.get('message')!r}",
        )
        rec.check(
            "① data == null",
            pwd_json.get("data") is None,
            f"data={pwd_json.get('data')!r}",
        )

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute("SELECT password_hash, must_change_pwd FROM user WHERE id=1")
            admin_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_after = cur.fetchone()["m"]
        rec.note(
            "① 请求后的库记录与日志",
            f"- admin 行：`must_change_pwd={admin_after['must_change_pwd']}`, `password_hash` 不变={admin_after['password_hash'] == admin_before['password_hash']}\n"
            f"- system_log 总数：{log_count_before} -> {log_count_after}，最大 id：{log_max_before} -> {log_max_after}",
        )
        rec.check(
            "① admin.password_hash 与请求前完全一致且 must_change_pwd==0",
            admin_after["password_hash"] == admin_before["password_hash"] and admin_after["must_change_pwd"] == 0,
            f"same_hash={admin_after['password_hash'] == admin_before['password_hash']} must_change_pwd={admin_after['must_change_pwd']}",
        )
        rec.check(
            "① system_log 总数与最大 id 不变（失败改密不写日志）",
            log_count_after == log_count_before and log_max_after == log_max_before,
            f"count={log_count_before}->{log_count_after} max={log_max_before}->{log_max_after}",
        )

        # ---- 原密码仍可登录 ----
        again_resp = client.post("/auth/login", json=login_body)
        again_json = again_resp.json() if again_resp.content else {}
        again_token = (again_json.get("data") or {}).get("token") or ""
        rec.note(
            "② 失败改密后用原密码 Admin@123 登录",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(login_body)}`\n"
            f"- 响应：HTTP {again_resp.status_code} / code={again_json.get('code')} / token 非空={bool(again_token)}",
        )
        rec.check(
            "② 原密码登录仍 HTTP 200 / code=0 / token 非空",
            again_resp.status_code == 200 and again_json.get("code") == 0 and len(again_token) > 0,
            f"status={again_resp.status_code} body={again_resp.text[:300]}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-02-02(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
