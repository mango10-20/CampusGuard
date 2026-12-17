r"""TC-02-06 重置后强制改密（API 部分）：管理员重置密码默认 Campus@123，置 must_change_pwd=1，
旧密码失效；用初始密码登录 mustChangePwd=true，改密后清零并可用新密码登录。

断言来源：openspec/specs/account-management/spec.md「重置密码与首次改密标记 / 使用默认初始密码重置」、
openspec/specs/web-account-management/spec.md「重置密码后强制改密」、
docs/course/测试用例表.md TC-02-06。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-02-06.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-02-06_{RUN_TS}.md"
TEMP_USERNAME = f"tc0206_api_{RUN_TS}"
INIT_PASSWORD = "Init@1234"
RESET_PASSWORD = "Campus@123"
NEW_PASSWORD = "Force@1234"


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
            f"# TC-02-06 执行报告（API） {RUN_TS}",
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


def test_TC_02_06_reset_force_change_api():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-02-06.py -q"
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
            "前置：admin 登录",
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
            "realName": "强制改密测试",
            "accountType": "personal",
            "staffId": 2,
            "roleIds": [3],
            "password": INIT_PASSWORD,
        }
        create_resp = client.post(
            "/users", json=create_body, headers={"Authorization": f"Bearer {admin_token}"}
        )
        create_json = create_resp.json() if create_resp.content else {}
        temp_id = (create_json.get("data") or {}).get("id")
        rec.note(
            "前置：创建临时个人账号",
            f"- 请求：`POST {BASE}/users` body=`{json.dumps(create_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {create_resp.status_code}\n```json\n{json.dumps(create_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "前置：创建临时账号 HTTP 200 / code=0 / mustChangePwd=false / roles=['viewer']",
            create_resp.status_code == 200
            and create_json.get("code") == 0
            and isinstance(temp_id, int)
            and temp_id > max_user_before
            and (create_json.get("data") or {}).get("mustChangePwd") is False
            and (create_json.get("data") or {}).get("roles") == ["viewer"],
            f"status={create_resp.status_code} body={create_resp.text[:400]}",
        )

        with conn.cursor() as cur:
            cur.execute(
                "SELECT password_hash, must_change_pwd, fail_count, locked_until FROM user WHERE id=%s",
                (temp_id,),
            )
            before_row = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_after_create = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_after_create = cur.fetchone()["m"]
        old_hash = before_row["password_hash"]
        rec.note(
            "前置：建账号后库记录与日志计数",
            f"- user 行：`must_change_pwd={before_row['must_change_pwd']}`, `fail_count={before_row['fail_count']}`, hash 前缀=`{old_hash[:7]}`\n"
            f"- system_log 总数：{log_count_after_create}，最大 id：{log_max_after_create}",
        )
        rec.check(
            "前置：初始 must_change_pwd==0、fail_count==0、password_hash 为 bcrypt",
            before_row["must_change_pwd"] == 0
            and before_row["fail_count"] == 0
            and old_hash.startswith("$2b$"),
            f"row={before_row}",
        )

        # ---- 管理员重置密码（不传请求体） ----
        reset_resp = client.post(
            f"/users/{temp_id}/reset-password",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        reset_json = reset_resp.json() if reset_resp.content else {}
        reset_data = reset_json.get("data") or {}
        rec.note(
            "① POST /users/{id}/reset-password（无请求体）",
            f"- 请求：`POST {BASE}/users/{temp_id}/reset-password`（不传请求体）\n"
            f"- 响应：HTTP {reset_resp.status_code}\n```json\n{json.dumps(reset_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "① 重置密码 HTTP 200 / code=0 / message='ok'",
            reset_resp.status_code == 200 and reset_json.get("code") == 0 and reset_json.get("message") == "ok",
            f"status={reset_resp.status_code} body={reset_resp.text[:400]}",
        )
        rec.check(
            "① data 恰 4 键 {userId, username, password, mustChangePwd} 且值正确（Campus@123 / true）",
            isinstance(reset_data, dict)
            and sorted(reset_data.keys()) == ["mustChangePwd", "password", "userId", "username"]
            and reset_data.get("userId") == temp_id
            and reset_data.get("username") == TEMP_USERNAME
            and reset_data.get("password") == RESET_PASSWORD
            and reset_data.get("mustChangePwd") is True,
            f"data={reset_data}",
        )

        with conn.cursor() as cur:
            cur.execute(
                "SELECT password_hash, must_change_pwd, fail_count, locked_until FROM user WHERE id=%s",
                (temp_id,),
            )
            after_reset_row = cur.fetchone()
            cur.execute(
                "SELECT id, user_id, module, action, target_type, target_id, success, detail "
                "FROM system_log WHERE module='account' AND action='user.reset_password' "
                "AND target_id=%s ORDER BY id DESC LIMIT 1",
                (str(temp_id),),
            )
            reset_log = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_after_reset = cur.fetchone()["c"]
        new_hash = after_reset_row["password_hash"]
        bcrypt_reset_ok = bcrypt.checkpw(RESET_PASSWORD.encode("utf-8"), new_hash.encode("utf-8"))
        bcrypt_init_ok = bcrypt.checkpw(INIT_PASSWORD.encode("utf-8"), new_hash.encode("utf-8"))
        detail_parsed = None
        try:
            detail_parsed = json.loads(reset_log["detail"]) if reset_log and reset_log["detail"] else None
        except Exception:
            detail_parsed = reset_log["detail"] if reset_log else None
        rec.note(
            "① 重置后的库记录与日志",
            f"- user 行：`must_change_pwd={after_reset_row['must_change_pwd']}`, `fail_count={after_reset_row['fail_count']}`, `locked_until={after_reset_row['locked_until']}`, hash 前缀=`{new_hash[:7]}`\n"
            f"- hash 与初始不同={new_hash != old_hash}；bcrypt Campus@123={bcrypt_reset_ok}、Init@1234={bcrypt_init_ok}\n"
            f"- system_log 总数：{log_count_after_create} -> {log_count_after_reset}\n"
            f"- 日志行：`{json.dumps(reset_log, ensure_ascii=False, default=str)}`（detail 解析={detail_parsed}）",
        )
        rec.check(
            "① 重置后 must_change_pwd==1、fail_count==0、locked_until IS NULL",
            after_reset_row["must_change_pwd"] == 1
            and after_reset_row["fail_count"] == 0
            and after_reset_row["locked_until"] is None,
            f"row={after_reset_row}",
        )
        rec.check(
            "① password_hash 为 bcrypt 新哈希，校验 Campus@123 为真、Init@1234 为假",
            new_hash != old_hash and new_hash.startswith("$2b$") and bcrypt_reset_ok and not bcrypt_init_ok,
            f"changed={new_hash != old_hash} prefix={new_hash[:7]} reset_ok={bcrypt_reset_ok} init_ok={bcrypt_init_ok}",
        )
        rec.check(
            "① system_log 新增 1 行 account/user.reset_password，user_id=1、target_type=user、target_id=临时账号 id、success=1，detail 含 username 与 mustChangePwd=true 且不含密码",
            log_count_after_reset == log_count_after_create + 1
            and reset_log is not None
            and reset_log["module"] == "account"
            and reset_log["action"] == "user.reset_password"
            and reset_log["user_id"] == 1
            and reset_log["target_type"] == "user"
            and reset_log["target_id"] == str(temp_id)
            and reset_log["success"] == 1
            and isinstance(detail_parsed, dict)
            and detail_parsed.get("username") == TEMP_USERNAME
            and detail_parsed.get("mustChangePwd") is True
            and RESET_PASSWORD not in json.dumps(reset_log, ensure_ascii=False, default=str)
            and NEW_PASSWORD not in json.dumps(reset_log, ensure_ascii=False, default=str),
            f"count={log_count_after_create}->{log_count_after_reset} log={reset_log} parsed={detail_parsed}",
        )

        # ---- ② 旧密码登录失败 ----
        old_resp, old_json, old_body = _login(client, TEMP_USERNAME, INIT_PASSWORD)
        rec.note(
            "② 旧密码 Init@1234 登录",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(old_body)}`\n"
            f"- 响应：HTTP {old_resp.status_code}\n```json\n{json.dumps(old_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "② 旧密码登录 HTTP 401 / code=40101 / data=null",
            old_resp.status_code == 401 and old_json.get("code") == 40101 and old_json.get("data") is None,
            f"status={old_resp.status_code} body={old_resp.text[:400]}",
        )

        # ---- ③ Campus@123 登录，mustChangePwd=true ----
        reset_login_resp, reset_login_json, reset_login_body = _login(client, TEMP_USERNAME, RESET_PASSWORD)
        reset_login_data = reset_login_json.get("data") or {}
        reset_login_user = reset_login_data.get("user") or {}
        reset_token = reset_login_data.get("token") or ""
        rec.note(
            "③ 初始密码 Campus@123 登录",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(reset_login_body)}`\n"
            f"- 响应：HTTP {reset_login_resp.status_code}\n```json\n{json.dumps(reset_login_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "③ Campus@123 登录 HTTP 200 / code=0 / token 非空 / user.username 正确 / mustChangePwd=true / roles=['viewer'] / accountType=personal",
            reset_login_resp.status_code == 200
            and reset_login_json.get("code") == 0
            and len(reset_token) > 0
            and reset_login_user.get("username") == TEMP_USERNAME
            and reset_login_user.get("mustChangePwd") is True
            and reset_login_user.get("roles") == ["viewer"]
            and reset_login_user.get("accountType") == "personal",
            f"status={reset_login_resp.status_code} body={reset_login_resp.text[:500]}",
        )

        # ---- ④ 改密后恢复 mustChangePwd=false ----
        pwd_body = {"oldPassword": RESET_PASSWORD, "newPassword": NEW_PASSWORD}
        pwd_resp = client.post(
            "/auth/password", json=pwd_body, headers={"Authorization": f"Bearer {reset_token}"}
        )
        pwd_json = pwd_resp.json() if pwd_resp.content else {}
        rec.note(
            "④ 用 Campus@123 登录的 token 修改密码为 Force@1234",
            f"- 请求：`POST {BASE}/auth/password` body=`{json.dumps(pwd_body)}`\n"
            f"- 响应：HTTP {pwd_resp.status_code}\n```json\n{json.dumps(pwd_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "④ 改密 HTTP 200 / code=0 / data=null",
            pwd_resp.status_code == 200 and pwd_json.get("code") == 0 and pwd_json.get("data") is None,
            f"status={pwd_resp.status_code} body={pwd_resp.text[:300]}",
        )
        final_resp, final_json, final_body = _login(client, TEMP_USERNAME, NEW_PASSWORD)
        final_data = final_json.get("data") or {}
        final_user = final_data.get("user") or {}
        rec.note(
            "④ 新密码 Force@1234 登录",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(final_body)}`\n"
            f"- 响应：HTTP {final_resp.status_code}\n```json\n{json.dumps(final_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "④ Force@1234 登录 HTTP 200 / code=0 / mustChangePwd=false",
            final_resp.status_code == 200
            and final_json.get("code") == 0
            and final_user.get("username") == TEMP_USERNAME
            and final_user.get("mustChangePwd") is False,
            f"status={final_resp.status_code} body={final_resp.text[:400]}",
        )

        with conn.cursor() as cur:
            cur.execute("SELECT must_change_pwd FROM user WHERE id=%s", (temp_id,))
            final_must = cur.fetchone()["must_change_pwd"]
            cur.execute(
                "SELECT id, user_id, module, action, success FROM system_log "
                "WHERE module='auth' AND action='auth.password_change' AND user_id=%s ORDER BY id DESC LIMIT 1",
                (temp_id,),
            )
            pwd_log = cur.fetchone()
        rec.note(
            "④ 改密后的库记录",
            f"- must_change_pwd={final_must}；auth.password_change 日志：`{json.dumps(pwd_log, ensure_ascii=False, default=str)}`",
        )
        rec.check(
            "④ 改密后 must_change_pwd==0，并新增 1 行 auth/auth.password_change 日志",
            final_must == 0
            and pwd_log is not None
            and pwd_log["module"] == "auth"
            and pwd_log["action"] == "auth.password_change"
            and pwd_log["user_id"] == temp_id
            and pwd_log["success"] == 1,
            f"must={final_must} log={pwd_log}",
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

    assert rec.failed == 0, f"TC-02-06(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
