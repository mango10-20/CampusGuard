r"""TC-01-08 停用后令牌失效（API 部分）：登录拿到 token 后账号被管理员停用，
原 token 调 /auth/me 立即返回 40101，停用账号再登录返回 40903。

断言来源：openspec/specs/user-auth/spec.md「账号状态变化后 token 失效」Scenario、
openspec/specs/account-management/spec.md「停用与重新启用普通账号」、
docs/04-接口契约.md §3 PATCH /users/{id}/status、docs/course/测试用例表.md TC-01-08。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-01-08.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-01-08_{RUN_TS}.md"

TARGET_USERNAME = "post-teach"
TARGET_USER_ID = 2
TARGET_PASSWORD = "Post@123"
ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "Admin@123"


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
            f"# TC-01-08 执行报告（API） {RUN_TS}",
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


def _fetch_user(cur, user_id):
    cur.execute(
        "SELECT id, username, account_type, status, deleted_at, fail_count, locked_until "
        "FROM user WHERE id=%s",
        (user_id,),
    )
    return cur.fetchone()


def test_TC_01_08_disabled_token_invalid():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-01-08.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            target_before = _fetch_user(cur, TARGET_USER_ID)
            admin_before = _fetch_user(cur, 1)
            cur.execute("SELECT COUNT(*) AS cnt FROM system_log WHERE action='user.status'")
            status_log_before = cur.fetchone()["cnt"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS max_id FROM system_log")
            max_log_before = cur.fetchone()["max_id"]

        rec.note(
            "前置：账号与日志基线",
            "- user(post-teach)：`" + json.dumps(target_before, ensure_ascii=False, default=str) + "`\n"
            "- user(admin)：`" + json.dumps(admin_before, ensure_ascii=False, default=str) + "`\n"
            f"- system_log(user.status) 条数：{status_log_before}，最大 id：{max_log_before}",
        )
        rec.check(
            "前置：post-teach(id=2) 启用未删除",
            target_before is not None
            and target_before["username"] == TARGET_USERNAME
            and target_before["status"] == 1
            and target_before["deleted_at"] is None,
            f"target_before={target_before}",
        )
        rec.check(
            "前置：admin(id=1) 启用未删除",
            admin_before is not None
            and admin_before["status"] == 1
            and admin_before["deleted_at"] is None,
            f"admin_before={admin_before}",
        )
        rec.check(
            "前置：system_log 中 user.status 初始 0 条",
            status_log_before == 0,
            f"cnt={status_log_before}",
        )

        # ---- ① post-teach 登录拿 token，停用前 /auth/me 有效 ----
        login_body = {"username": TARGET_USERNAME, "password": TARGET_PASSWORD}
        resp_login = client.post("/auth/login", json=login_body)
        login_json = resp_login.json() if resp_login.content else {}
        login_data = login_json.get("data") or {}
        target_token = login_data.get("token") or ""
        rec.note(
            "① post-teach 停用前登录请求与响应",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(login_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp_login.status_code}\n```json\n{json.dumps(login_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "① post-teach 登录 HTTP 200 / code=0 / token 非空",
            resp_login.status_code == 200
            and login_json.get("code") == 0
            and isinstance(target_token, str)
            and len(target_token) > 0,
            f"status={resp_login.status_code} body={resp_login.text[:500]}",
        )

        me_before = client.get("/auth/me", headers={"Authorization": f"Bearer {target_token}"})
        me_before_json = me_before.json() if me_before.content else {}
        rec.note(
            "① 停用前原 token 请求 /auth/me",
            f"- 响应：HTTP {me_before.status_code}\n```json\n{json.dumps(me_before_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "① 停用前原 token 请求 /auth/me 返回 HTTP 200 / code=0 / username=post-teach",
            me_before.status_code == 200
            and me_before_json.get("code") == 0
            and (me_before_json.get("data") or {}).get("user", {}).get("username") == TARGET_USERNAME,
            f"status={me_before.status_code} body={me_before.text[:500]}",
        )

        # ---- ② admin 登录并停用 post-teach ----
        admin_login_body = {"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD}
        resp_admin = client.post("/auth/login", json=admin_login_body)
        admin_json = resp_admin.json() if resp_admin.content else {}
        admin_token = (admin_json.get("data") or {}).get("token") or ""
        rec.note(
            "② admin 登录请求与响应",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(admin_login_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp_admin.status_code}\n```json\n{json.dumps(admin_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "② admin 登录 HTTP 200 / code=0 / token 非空",
            resp_admin.status_code == 200
            and admin_json.get("code") == 0
            and isinstance(admin_token, str)
            and len(admin_token) > 0,
            f"status={resp_admin.status_code} body={resp_admin.text[:500]}",
        )

        patch_body = {"status": 0}
        resp_patch = client.patch(
            f"/users/{TARGET_USER_ID}/status",
            json=patch_body,
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        patch_json = resp_patch.json() if resp_patch.content else {}
        patch_data = patch_json.get("data") or {}
        rec.note(
            "② 停用 post-teach 请求与响应",
            f"- 请求：`PATCH {BASE}/users/{TARGET_USER_ID}/status` body=`{json.dumps(patch_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp_patch.status_code}\n```json\n{json.dumps(patch_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "② PATCH /users/2/status HTTP 200 / code=0 / data.id=2 / data.status=0",
            resp_patch.status_code == 200
            and patch_json.get("code") == 0
            and patch_data.get("id") == TARGET_USER_ID
            and patch_data.get("status") == 0,
            f"status={resp_patch.status_code} body={resp_patch.text[:600]}",
        )

        with conn.cursor() as cur:
            target_after = _fetch_user(cur, TARGET_USER_ID)
            cur.execute(
                "SELECT id, user_id, module, action, target_type, target_id, success, detail "
                "FROM system_log WHERE action='user.status' ORDER BY id DESC LIMIT 1"
            )
            status_log = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS cnt FROM system_log WHERE action='user.status'")
            status_log_after = cur.fetchone()["cnt"]
        rec.note(
            "② 停用后的库记录与日志",
            "- user(post-teach)：`" + json.dumps(target_after, ensure_ascii=False, default=str) + "`\n"
            "- system_log(user.status) 最新一条：`" + json.dumps(status_log, ensure_ascii=False, default=str) + "`\n"
            f"- 条数：{status_log_before} -> {status_log_after}",
        )
        rec.check(
            "② 库中 post-teach.status == 0 且 deleted_at 仍为 NULL",
            target_after is not None
            and target_after["status"] == 0
            and target_after["deleted_at"] is None,
            f"target_after={target_after}",
        )
        rec.check(
            "② system_log 新增 1 条 module=account / action=user.status / user_id=1 / target_type=user / target_id='2' / success=1",
            status_log_after == status_log_before + 1
            and status_log is not None
            and status_log["module"] == "account"
            and status_log["action"] == "user.status"
            and status_log["user_id"] == 1
            and status_log["target_type"] == "user"
            and status_log["target_id"] == str(TARGET_USER_ID)
            and status_log["success"] == 1,
            f"after={status_log_after} row={status_log}",
        )

        # ---- ③ 原 token 立即失效：401 / 40101 / data=null ----
        me_after = client.get("/auth/me", headers={"Authorization": f"Bearer {target_token}"})
        me_after_json = me_after.json() if me_after.content else {}
        rec.note(
            "③ 停用后用原 token 请求 /auth/me",
            f"- 响应：HTTP {me_after.status_code}\n```json\n{json.dumps(me_after_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "③ 原 token 请求 /auth/me HTTP 401",
            me_after.status_code == 401,
            f"status={me_after.status_code} body={me_after.text[:500]}",
        )
        rec.check(
            "③ 原 token 请求 /auth/me code == 40101",
            me_after_json.get("code") == 40101,
            f"code={me_after_json.get('code')} message={me_after_json.get('message')!r}",
        )
        rec.check(
            "③ 原 token 请求 /auth/me data == null",
            me_after_json.get("data") is None,
            f"data={me_after_json.get('data')!r}",
        )

        # ---- ④ 停用后重新登录：409 / 40903 / data=null / 不签发 token ----
        relogin_body = {"username": TARGET_USERNAME, "password": TARGET_PASSWORD}
        resp_relogin = client.post("/auth/login", json=relogin_body)
        relogin_json = resp_relogin.json() if resp_relogin.content else {}
        rec.note(
            "④ 停用后重新登录请求与响应",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(relogin_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp_relogin.status_code}\n```json\n{json.dumps(relogin_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "④ 停用后正确密码登录 HTTP 409 / code=40903 / data=null",
            resp_relogin.status_code == 409
            and relogin_json.get("code") == 40903
            and relogin_json.get("data") is None,
            f"status={resp_relogin.status_code} body={resp_relogin.text[:500]}",
        )
        rec.check(
            "④ 停用后登录响应不含 token",
            "token" not in resp_relogin.text,
            f"body={resp_relogin.text[:500]}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        # 收尾恢复 post-teach 启用，避免污染同一 pytest 会话中后续用例（如 TC-IT-03）
        if conn is not None:
            try:
                with conn.cursor() as cur:
                    cur.execute("UPDATE user SET status=1 WHERE id=%s", (TARGET_USER_ID,))
            except Exception:
                pass
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-01-08(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
