r"""TC-02-01 正常修改密码（API 部分）：正确旧密码改密成功，must_change_pwd 清零，
写 auth.password_change 日志，旧密码失效、新密码可登录。

断言来源：openspec/specs/user-auth/spec.md「修改自己的密码 / 正确旧密码修改成功」、
docs/04-接口契约.md §2、docs/course/测试用例表.md TC-02-01。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-02-01.py -q
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import bcrypt
import httpx
import pymysql

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://127.0.0.1:8000/api/v1"
REPORT_DIR = ROOT / "tests" / "reports"
RUN_TS = datetime.now().strftime("%Y%m%d_%H%M%S")
REPORT_PATH = REPORT_DIR / f"run_TC-02-01_{RUN_TS}.md"
TEMP_USERNAME = f"tc0201_api_{RUN_TS}"
OLD_PASSWORD = "Init@1234"
NEW_PASSWORD = "NewPass@1234"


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
            f"# TC-02-01 执行报告（API） {RUN_TS}",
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


def _login(client, username, password):
    body = {"username": username, "password": password}
    resp = client.post("/auth/login", json=body)
    return resp, (resp.json() if resp.content else {}), body


def test_TC_02_01_change_password_api():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-02-01.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    temp_id = None
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_before = cur.fetchone()["m"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM user")
            max_user_before = cur.fetchone()["m"]

        admin_resp, admin_json, _ = _login(client, "admin", "Admin@123")
        admin_token = (admin_json.get("data") or {}).get("token") or ""
        rec.note(
            "前置：admin 登录与基线计数",
            f"- 响应 HTTP {admin_resp.status_code} / code={admin_json.get('code')}\n"
            f"- system_log 总数：{log_count_before}，最大 id：{log_max_before}，最大 user.id：{max_user_before}",
        )
        rec.check(
            "前置：admin 登录成功",
            admin_resp.status_code == 200 and admin_json.get("code") == 0 and len(admin_token) > 0,
            f"status={admin_resp.status_code}",
        )

        # ---- 创建临时账号 ----
        create_body = {
            "username": TEMP_USERNAME,
            "realName": "改密接口测试",
            "accountType": "personal",
            "staffId": 2,
            "roleIds": [3],
            "password": OLD_PASSWORD,
        }
        create_resp = client.post(
            "/users", json=create_body, headers={"Authorization": f"Bearer {admin_token}"}
        )
        create_json = create_resp.json() if create_resp.content else {}
        temp_id = (create_json.get("data") or {}).get("id")
        rec.note(
            "① 创建临时个人账号",
            f"- 请求：`POST {BASE}/users` body=`{json.dumps(create_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {create_resp.status_code}\n```json\n{json.dumps(create_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "① 创建临时账号 HTTP 200 / code=0 / mustChangePwd=false",
            create_resp.status_code == 200
            and create_json.get("code") == 0
            and isinstance(temp_id, int)
            and temp_id > max_user_before
            and (create_json.get("data") or {}).get("mustChangePwd") is False,
            f"status={create_resp.status_code} body={create_resp.text[:400]}",
        )

        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, username, password_hash, must_change_pwd, fail_count FROM user WHERE id=%s",
                (temp_id,),
            )
            before_row = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_before_change = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_before_change = cur.fetchone()["m"]
        old_hash = before_row["password_hash"]
        rec.note(
            "① 改密前库记录",
            f"- `{json.dumps(before_row, ensure_ascii=False, default=str)}`",
        )
        rec.check(
            "① 改密前 must_change_pwd==0、fail_count==0、password_hash 为 bcrypt",
            before_row is not None
            and before_row["must_change_pwd"] == 0
            and before_row["fail_count"] == 0
            and old_hash.startswith("$2b$"),
            f"row={before_row}",
        )

        # ---- 临时账号登录拿 token ----
        login_resp, login_json, login_body = _login(client, TEMP_USERNAME, OLD_PASSWORD)
        token = (login_json.get("data") or {}).get("token") or ""
        user = (login_json.get("data") or {}).get("user") or {}
        rec.note(
            "② 临时账号登录",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(login_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {login_resp.status_code}\n```json\n{json.dumps(login_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "② 临时账号登录 HTTP 200 / code=0 / token 非空 / mustChangePwd=false",
            login_resp.status_code == 200
            and login_json.get("code") == 0
            and len(token) > 0
            and user.get("username") == TEMP_USERNAME
            and user.get("mustChangePwd") is False,
            f"status={login_resp.status_code} body={login_resp.text[:400]}",
        )

        # ---- 修改密码 ----
        pwd_body = {"oldPassword": OLD_PASSWORD, "newPassword": NEW_PASSWORD}
        pwd_resp = client.post(
            "/auth/password", json=pwd_body, headers={"Authorization": f"Bearer {token}"}
        )
        pwd_json = pwd_resp.json() if pwd_resp.content else {}
        rec.note(
            "③ POST /auth/password 修改密码",
            f"- 请求：`POST {BASE}/auth/password` body=`{json.dumps(pwd_body)}`\n"
            f"- 响应：HTTP {pwd_resp.status_code}\n```json\n{json.dumps(pwd_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "③ 改密 HTTP 200 / code=0 / message='ok' / data=null",
            pwd_resp.status_code == 200
            and pwd_json.get("code") == 0
            and pwd_json.get("message") == "ok"
            and pwd_json.get("data") is None,
            f"status={pwd_resp.status_code} body={pwd_resp.text[:400]}",
        )

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, password_hash, must_change_pwd FROM user WHERE id=%s",
                (temp_id,),
            )
            after_row = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_after = cur.fetchone()["c"]
            cur.execute(
                "SELECT id, user_id, module, action, target_type, target_id, success, detail "
                "FROM system_log WHERE module='auth' AND action='auth.password_change' "
                "AND user_id=%s ORDER BY id DESC LIMIT 1",
                (temp_id,),
            )
            pwd_log = cur.fetchone()
        new_hash = after_row["password_hash"]
        bcrypt_new_ok = bcrypt.checkpw(NEW_PASSWORD.encode("utf-8"), new_hash.encode("utf-8"))
        bcrypt_old_ok = bcrypt.checkpw(OLD_PASSWORD.encode("utf-8"), new_hash.encode("utf-8"))
        rec.note(
            "③ 改密后的库记录与日志",
            f"- user 行：`id={after_row['id']}`, `must_change_pwd={after_row['must_change_pwd']}`, hash 前缀=`{new_hash[:7]}`\n"
            f"- hash 与改密前不同：{new_hash != old_hash}；bcrypt 新密码校验={bcrypt_new_ok}，旧密码校验={bcrypt_old_ok}\n"
            f"- system_log 总数（建账号后/改密前）：{log_count_before_change} -> {log_count_after}（最大 id {log_max_before_change} -> {pwd_log['id'] if pwd_log else None}），auth.password_change 行：`{json.dumps(pwd_log, ensure_ascii=False, default=str)}`",
        )
        rec.check(
            "③ must_change_pwd == 0",
            after_row["must_change_pwd"] == 0,
            f"must_change_pwd={after_row['must_change_pwd']}",
        )
        rec.check(
            "③ password_hash 与修改前不同、以 $2b$ 开头，bcrypt 校验新密码为真、旧密码为假",
            new_hash != old_hash
            and new_hash.startswith("$2b$")
            and bcrypt_new_ok
            and not bcrypt_old_ok,
            f"hash_changed={new_hash != old_hash} prefix={new_hash[:7]} new_ok={bcrypt_new_ok} old_ok={bcrypt_old_ok}",
        )
        rec.check(
            "③ system_log 新增 1 行 module='auth' / action='auth.password_change' / user_id=临时账号 id / success=1",
            log_count_after == log_count_before_change + 1
            and pwd_log is not None
            and pwd_log["id"] > log_max_before_change
            and pwd_log["module"] == "auth"
            and pwd_log["action"] == "auth.password_change"
            and pwd_log["user_id"] == temp_id
            and pwd_log["success"] == 1,
            f"count={log_count_before_change}->{log_count_after} max={log_max_before_change}->{pwd_log['id'] if pwd_log else None} log={pwd_log}",
        )
        rec.check(
            "③ auth.password_change 日志 detail 不含明文密码 NewPass@1234 / Init@1234",
            pwd_log is not None
            and "NewPass@1234" not in json.dumps(pwd_log, ensure_ascii=False, default=str)
            and "Init@1234" not in json.dumps(pwd_log, ensure_ascii=False, default=str),
            f"log={pwd_log}",
        )

        # ---- 旧密码登录失败 ----
        old_resp, old_json, old_body = _login(client, TEMP_USERNAME, OLD_PASSWORD)
        rec.note(
            "④ 旧密码登录",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(old_body)}`\n"
            f"- 响应：HTTP {old_resp.status_code}\n```json\n{json.dumps(old_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "④ 旧密码登录 HTTP 401 / code=40101 / message='用户名或密码错误' / data=null",
            old_resp.status_code == 401
            and old_json.get("code") == 40101
            and old_json.get("message") == "用户名或密码错误"
            and old_json.get("data") is None,
            f"status={old_resp.status_code} body={old_resp.text[:400]}",
        )

        # ---- 新密码登录成功 ----
        new_resp, new_json, new_body = _login(client, TEMP_USERNAME, NEW_PASSWORD)
        new_data = new_json.get("data") or {}
        new_user = new_data.get("user") or {}
        rec.note(
            "⑤ 新密码登录",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(new_body)}`\n"
            f"- 响应：HTTP {new_resp.status_code}\n```json\n{json.dumps(new_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "⑤ 新密码登录 HTTP 200 / code=0 / token 非空 / username 正确 / mustChangePwd=false",
            new_resp.status_code == 200
            and new_json.get("code") == 0
            and isinstance(new_data.get("token"), str)
            and len(new_data.get("token")) > 0
            and new_user.get("username") == TEMP_USERNAME
            and new_user.get("mustChangePwd") is False,
            f"status={new_resp.status_code} body={new_resp.text[:400]}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT id FROM user WHERE username=%s", (TEMP_USERNAME,))
                    ids = [r["id"] for r in cur.fetchall()]
                    if temp_id is not None and temp_id not in ids:
                        ids.append(temp_id)
                    for uid in ids:
                        cur.execute(
                            "DELETE FROM system_log WHERE (target_type='user' AND target_id=%s) OR user_id=%s",
                            (str(uid), uid),
                        )
                        cur.execute("DELETE FROM user_role WHERE user_id=%s", (uid,))
                        cur.execute("DELETE FROM user WHERE id=%s", (uid,))
                    cur.execute("SELECT COUNT(*) AS c FROM system_log")
                    log_count_after_cleanup = cur.fetchone()["c"]
                rec.check(
                    "收尾：清理临时账号后 system_log 总数恢复执行前",
                    log_count_after_cleanup == log_count_before,
                    f"before={log_count_before} after={log_count_after_cleanup}",
                )
            except Exception:
                pass
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-02-01(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
