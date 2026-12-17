r"""TC-01-04 密码错误（API 部分）：错误密码登录返回 40101「用户名或密码错误」，fail_count 加 1 且不锁定。

断言来源：openspec/specs/user-auth/spec.md「密码错误返回 40101」「用户名不存在返回 40101」、
openspec/specs/web-shell/spec.md 业务错误被拒绝并带错误码（响应体 40101/message 示例）、
docs/course/测试用例表.md TC-01-04、docs/course/用例规约表.md 异常事件流 5.1。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-01-04.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-01-04_{RUN_TS}.md"

WRONG_PASSWORD = "Wrong@12345"
UNKNOWN_USER = "no-such-user-tc0104"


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
            f"# TC-01-04 执行报告（API） {RUN_TS}",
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


def test_TC_01_04_wrong_password():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-01-04.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, username, status, fail_count, locked_until, deleted_at FROM user WHERE username='admin'"
            )
            admin_before = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS cnt FROM user WHERE username=%s", (UNKNOWN_USER,))
            unknown_cnt = cur.fetchone()["cnt"]

        rec.note(
            "前置：admin 账号基线",
            "- user(admin)：`" + json.dumps(admin_before, ensure_ascii=False, default=str) + "`\n"
            f"- 不存在用户名 `{UNKNOWN_USER}` 计数：{unknown_cnt}",
        )
        rec.check(
            "前置：admin 启用未锁定且 fail_count=0",
            admin_before is not None
            and admin_before["id"] == 1
            and admin_before["status"] == 1
            and admin_before["fail_count"] == 0
            and admin_before["locked_until"] is None
            and admin_before["deleted_at"] is None,
            f"admin_before={admin_before}",
        )
        rec.check(
            f"前置：用户名 {UNKNOWN_USER} 不存在",
            unknown_cnt == 0,
            f"cnt={unknown_cnt}",
        )

        # ---- 正确用户名 + 错误密码 ----
        login_body = {"username": "admin", "password": WRONG_PASSWORD}
        resp = client.post("/auth/login", json=login_body)
        resp_json = resp.json() if resp.content else {}
        rec.note(
            "错误密码登录请求与响应",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(login_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp.status_code}\n```json\n{json.dumps(resp_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check("HTTP 401", resp.status_code == 401,
                  f"status={resp.status_code} body={resp.text[:800]}")
        rec.check("code == 40101", resp_json.get("code") == 40101,
                  f"code={resp_json.get('code')} message={resp_json.get('message')!r}")
        rec.check("data == null", resp_json.get("data") is None,
                  f"data={resp_json.get('data')!r}")
        rec.check("message == 用户名或密码错误",
                  resp_json.get("message") == "用户名或密码错误",
                  f"message={resp_json.get('message')!r}")

        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, username, status, fail_count, locked_until, deleted_at FROM user WHERE username='admin'"
            )
            admin_after = cur.fetchone()
        rec.note(
            "登录失败后的 admin 库记录",
            "- user(admin)：`" + json.dumps(admin_after, ensure_ascii=False, default=str) + "`",
        )
        rec.check(
            "库中 admin.fail_count == 1（原 0 加 1）",
            admin_after is not None and admin_after["fail_count"] == 1,
            f"fail_count={admin_after['fail_count'] if admin_after else None}",
        )
        rec.check(
            "库中 admin.locked_until 仍为 NULL（1 次失败不锁定）",
            admin_after is not None and admin_after["locked_until"] is None,
            f"locked_until={admin_after['locked_until'] if admin_after else None}",
        )
        rec.check(
            "库中 admin.status 仍为 1",
            admin_after is not None and admin_after["status"] == 1,
            f"status={admin_after['status'] if admin_after else None}",
        )

        # ---- 不存在的用户名 + 错误密码 ----
        unknown_body = {"username": UNKNOWN_USER, "password": WRONG_PASSWORD}
        resp2 = client.post("/auth/login", json=unknown_body)
        resp2_json = resp2.json() if resp2.content else {}
        rec.note(
            "不存在用户名登录请求与响应",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(unknown_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp2.status_code}\n```json\n{json.dumps(resp2_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check("不存在用户名登录返回 HTTP 401",
                  resp2.status_code == 401,
                  f"status={resp2.status_code} body={resp2.text[:800]}")
        rec.check("不存在用户名登录 code == 40101",
                  resp2_json.get("code") == 40101,
                  f"code={resp2_json.get('code')}")
        rec.check("不存在用户名登录 data == null",
                  resp2_json.get("data") is None,
                  f"data={resp2_json.get('data')!r}")
        rec.check(
            "不存在用户名登录 message == 用户名或密码错误（与密码错误一致，不透露账号是否存在）",
            resp2_json.get("message") == "用户名或密码错误",
            f"message={resp2_json.get('message')!r}",
        )
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS cnt FROM user WHERE username=%s", (UNKNOWN_USER,))
            unknown_after = cur.fetchone()["cnt"]
        rec.check(
            "不存在用户名登录后未创建任何 user 记录",
            unknown_after == 0,
            f"cnt={unknown_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-01-04(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
