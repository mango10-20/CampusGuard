r"""TC-07-01 新增个人账号（API）：admin 新增个人账号成功，绑定 staff_id，
写 user.create 日志，bcrypt 存储密码，新账号可登录。

断言来源：openspec/specs/account-management/spec.md「个人账号新增 / 新增个人账号成功」、
docs/04-接口契约.md §3、docs/course/测试用例表.md TC-07-01。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-07-01.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-07-01_{RUN_TS}.md"
TEMP_USERNAME = f"tc0701_personal_{RUN_TS}"
TEMP_PASSWORD = "Test@1234"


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
            f"# TC-07-01 执行报告（API） {RUN_TS}",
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


def test_TC_07_01_create_personal_account():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-07-01.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    new_id = None
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM user WHERE deleted_at IS NULL")
            users_before = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM user")
            users_total_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM user")
            max_user_before = cur.fetchone()["m"]
            cur.execute("SELECT COUNT(*) AS c FROM user_role")
            roles_before = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_before = cur.fetchone()["m"]

        admin_resp = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        admin_json = admin_resp.json() if admin_resp.content else {}
        admin_token = (admin_json.get("data") or {}).get("token") or ""
        roles_resp = client.get("/roles", headers={"Authorization": f"Bearer {admin_token}"})
        roles_json = roles_resp.json() if roles_resp.content else {}
        admin_role = next((r for r in (roles_json.get("data") or []) if r.get("code") == "admin"), None)
        admin_perms = admin_role.get("permissions") if admin_role else None
        rec.note(
            "前置：admin 登录与基线计数",
            f"- admin 登录 HTTP {admin_resp.status_code} / code={admin_json.get('code')} / token 非空={bool(admin_token)}\n"
            f"- 非删除 user 数：{users_before}，user 总行数：{users_total_before}，最大 user.id：{max_user_before}，user_role 总数：{roles_before}\n"
            f"- system_log 总数：{log_count_before}，最大 id：{log_max_before}\n"
            f"- admin 角色权限点：{json.dumps(admin_perms, ensure_ascii=False)}",
        )
        rec.check(
            "前置：admin 登录成功且角色 admin 有 15 项权限点",
            admin_resp.status_code == 200
            and admin_json.get("code") == 0
            and len(admin_token) > 0
            and isinstance(admin_perms, list)
            and len(admin_perms) == 15
            and users_before == 8,
            f"status={admin_resp.status_code} perms={admin_perms} users_before={users_before}",
        )

        create_body = {
            "username": TEMP_USERNAME,
            "realName": "测试人员",
            "accountType": "personal",
            "staffId": 2,
            "dept": "保卫处 · 信息科",
            "phone": "13800000001",
            "roleIds": [1],
            "password": TEMP_PASSWORD,
        }
        create_resp = client.post(
            "/users", json=create_body, headers={"Authorization": f"Bearer {admin_token}"}
        )
        create_json = create_resp.json() if create_resp.content else {}
        data = create_json.get("data") or {}
        new_id = data.get("id")
        rec.note(
            "① POST /api/v1/users 新增个人账号",
            f"- 请求 body：`{json.dumps(create_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {create_resp.status_code}\n```json\n{json.dumps(create_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "① HTTP 200 / code=0 / message='ok'",
            create_resp.status_code == 200 and create_json.get("code") == 0 and create_json.get("message") == "ok",
            f"status={create_resp.status_code} body={create_resp.text[:400]}",
        )
        rec.check(
            "① data.id 为正整数且大于基线最大 id，username 正确",
            isinstance(new_id, int) and new_id > max_user_before and data.get("username") == TEMP_USERNAME,
            f"id={new_id} max_before={max_user_before} username={data.get('username')}",
        )
        rec.check(
            "① 个人账号字段：realName='测试人员'、accountType='personal'、staffId=2、staffName='陈明'、areaId=null、areaName=null",
            data.get("realName") == "测试人员"
            and data.get("accountType") == "personal"
            and data.get("staffId") == 2
            and data.get("staffName") == "陈明"
            and data.get("areaId") is None
            and data.get("areaName") is None,
            f"data={json.dumps(data, ensure_ascii=False)[:500]}",
        )
        rec.check(
            "① dept='保卫处 · 信息科'、phone='13800000001'、status=1、roles=['admin']、roleIds=[1]",
            data.get("dept") == "保卫处 · 信息科"
            and data.get("phone") == "13800000001"
            and data.get("status") == 1
            and data.get("roles") == ["admin"]
            and data.get("roleIds") == [1],
            f"data={data}",
        )
        rec.check(
            "① permissions 等于 admin 角色 15 项权限点，mustChangePwd=false，createdAt/updatedAt 非空",
            data.get("permissions") == admin_perms
            and data.get("mustChangePwd") is False
            and isinstance(data.get("createdAt"), str)
            and len(data.get("createdAt")) > 0
            and isinstance(data.get("updatedAt"), str)
            and len(data.get("updatedAt")) > 0,
            f"perms_eq={data.get('permissions') == admin_perms} mustChangePwd={data.get('mustChangePwd')} createdAt={data.get('createdAt')}",
        )

        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, username, real_name, account_type, staff_id, area_id, dept, phone, status, "
                "must_change_pwd, deleted_at, password_hash FROM user WHERE id=%s",
                (new_id,),
            )
            row = cur.fetchone()
            cur.execute("SELECT role_id FROM user_role WHERE user_id=%s ORDER BY role_id", (new_id,))
            ur = [r["role_id"] for r in cur.fetchall()]
            cur.execute("SELECT COUNT(*) AS c FROM user WHERE deleted_at IS NULL")
            users_after = cur.fetchone()["c"]
            cur.execute(
                "SELECT id, user_id, module, action, target_type, target_id, success, detail "
                "FROM system_log WHERE module='account' AND action='user.create' "
                "AND target_id=%s ORDER BY id DESC LIMIT 1",
                (str(new_id),),
            )
            log_row = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_after = cur.fetchone()["m"]
        detail_parsed = None
        try:
            detail_parsed = json.loads(log_row["detail"]) if log_row and log_row["detail"] else None
        except Exception:
            detail_parsed = log_row["detail"] if log_row else None
        hash_ok = bcrypt.checkpw(TEMP_PASSWORD.encode("utf-8"), row["password_hash"].encode("utf-8"))
        rec.note(
            "① 数据库记录",
            f"- user 行：`{json.dumps({k: v for k, v in row.items() if k != 'password_hash'}, ensure_ascii=False, default=str)}`\n"
            f"- password_hash：前缀=`{row['password_hash'][:7]}`，不等于明文={row['password_hash'] != TEMP_PASSWORD}，bcrypt(Test@1234)={hash_ok}\n"
            f"- user_role.role_id={ur}，非删除 user 数：{users_before} -> {users_after}\n"
            f"- user.create 日志：`{json.dumps(log_row, ensure_ascii=False, default=str)}`（detail 解析={detail_parsed}）\n"
            f"- system_log 总数/最大 id：{log_count_before}/{log_max_before} -> {log_count_after}/{log_max_after}",
        )
        rec.check(
            "① DB user 行字段完整：personal/staff_id=2/area_id IS NULL/status=1/must_change_pwd=0/deleted_at IS NULL",
            row is not None
            and row["username"] == TEMP_USERNAME
            and row["real_name"] == "测试人员"
            and row["account_type"] == "personal"
            and row["staff_id"] == 2
            and row["area_id"] is None
            and row["dept"] == "保卫处 · 信息科"
            and row["phone"] == "13800000001"
            and row["status"] == 1
            and row["must_change_pwd"] == 0
            and row["deleted_at"] is None,
            f"row={row}",
        )
        rec.check(
            "① password_hash 以 $2b$ 开头、不等于明文且 bcrypt 校验 Test@1234 为真",
            row["password_hash"].startswith("$2b$")
            and row["password_hash"] != TEMP_PASSWORD
            and hash_ok,
            f"prefix={row['password_hash'][:7]} hash_ok={hash_ok}",
        )
        rec.check(
            "① user_role 仅 1 行 role_id=1，非删除 user 数 8 -> 9",
            ur == [1] and users_after == users_before + 1,
            f"ur={ur} users={users_before}->{users_after}",
        )
        rec.check(
            "① system_log 新增 1 行 module='account' / action='user.create' / user_id=1 / target_type='user' / target_id=str(new_id) / success=1",
            log_count_after == log_count_before + 1
            and log_max_after > log_max_before
            and log_row is not None
            and log_row["id"] > log_max_before
            and log_row["module"] == "account"
            and log_row["action"] == "user.create"
            and log_row["user_id"] == 1
            and log_row["target_type"] == "user"
            and log_row["target_id"] == str(new_id)
            and log_row["success"] == 1,
            f"count={log_count_before}->{log_count_after} max={log_max_before}->{log_max_after} log={log_row}",
        )
        rec.check(
            "① user.create 日志 detail 解析含 username/accountType='personal'/roleIds=[1]，且全文不含明文 Test@1234",
            isinstance(detail_parsed, dict)
            and detail_parsed.get("username") == TEMP_USERNAME
            and detail_parsed.get("accountType") == "personal"
            and detail_parsed.get("roleIds") == [1]
            and TEMP_PASSWORD not in json.dumps(log_row, ensure_ascii=False, default=str),
            f"detail={detail_parsed} log={log_row}",
        )

        # ---- 新账号登录 ----
        login_body = {"username": TEMP_USERNAME, "password": TEMP_PASSWORD}
        login_resp = client.post("/auth/login", json=login_body)
        login_json = login_resp.json() if login_resp.content else {}
        login_data = login_json.get("data") or {}
        login_user = login_data.get("user") or {}
        rec.note(
            "① 新账号登录",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(login_body)}`\n"
            f"- 响应：HTTP {login_resp.status_code}\n```json\n{json.dumps(login_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "① 新账号 Test@1234 登录 HTTP 200 / code=0 / token 非空 / username 正确 / accountType=personal / staffId=2 / roles=['admin'] / mustChangePwd=false",
            login_resp.status_code == 200
            and login_json.get("code") == 0
            and isinstance(login_data.get("token"), str)
            and len(login_data.get("token")) > 0
            and login_user.get("username") == TEMP_USERNAME
            and login_user.get("accountType") == "personal"
            and login_user.get("staffId") == 2
            and login_user.get("roles") == ["admin"]
            and login_user.get("mustChangePwd") is False,
            f"status={login_resp.status_code} body={login_resp.text[:500]}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT id FROM user WHERE username=%s", (TEMP_USERNAME,))
                    ids = [r["id"] for r in cur.fetchall()]
                    if new_id is not None and new_id not in ids:
                        ids.append(new_id)
                    for uid in ids:
                        cur.execute(
                            "DELETE FROM system_log WHERE (target_type='user' AND target_id=%s) OR user_id=%s",
                            (str(uid), uid),
                        )
                        cur.execute("DELETE FROM user_role WHERE user_id=%s", (uid,))
                        cur.execute("DELETE FROM user WHERE id=%s", (uid,))
                    cur.execute("SELECT COUNT(*) AS c FROM system_log")
                    log_count_after_cleanup = cur.fetchone()["c"]
                    cur.execute("SELECT COUNT(*) AS c FROM user WHERE deleted_at IS NULL")
                    users_after_cleanup = cur.fetchone()["c"]
                rec.check(
                    "收尾：清理临时账号后 system_log 总数与非删除账号数恢复执行前",
                    log_count_after_cleanup == log_count_before and users_after_cleanup == users_before,
                    f"log={log_count_before}->{log_count_after_cleanup} users={users_before}->{users_after_cleanup}",
                )
            except Exception:
                pass
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-07-01(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
