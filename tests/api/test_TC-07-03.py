r"""TC-07-03 用户名重复（API）：新增账号时用户名重复（含首尾空白 trim 后重复）
返回 409/40902，空白用户名返回 40001，且不落库、不写日志。

断言来源：openspec/specs/account-management/spec.md「个人账号新增 / 用户名为空或重复返回 40001/40902」、
docs/course/测试用例表.md TC-07-03。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-07-03.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-07-03_{RUN_TS}.md"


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
            f"# TC-07-03 执行报告（API） {RUN_TS}",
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


def test_TC_07_03_duplicate_username():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-07-03.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM user")
            users_total_before = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM user WHERE deleted_at IS NULL")
            users_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM user")
            max_user_before = cur.fetchone()["m"]
            cur.execute("SELECT COUNT(*) AS c FROM user_role")
            user_role_before = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_before = cur.fetchone()["m"]
            cur.execute("SELECT id, username, account_type, role_ids FROM (SELECT u.id, u.username, u.account_type, GROUP_CONCAT(ur.role_id ORDER BY ur.role_id) AS role_ids FROM user u LEFT JOIN user_role ur ON ur.user_id=u.id WHERE u.id=1 GROUP BY u.id) t")
            admin_row = cur.fetchone()

        admin_resp = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        admin_json = admin_resp.json() if admin_resp.content else {}
        admin_token = (admin_json.get("data") or {}).get("token") or ""
        rec.note(
            "前置：admin 登录与基线计数",
            f"- admin 登录 HTTP {admin_resp.status_code} / code={admin_json.get('code')} / token 非空={bool(admin_token)}\n"
            f"- user 总数：{users_total_before}，非删除：{users_before}，最大 id：{max_user_before}，user_role 总数：{user_role_before}\n"
            f"- system_log 总数：{log_count_before}，最大 id：{log_max_before}\n"
            f"- baseline 账号 admin（id=1）：`{admin_row}`",
        )
        rec.check(
            "前置：admin 登录成功，baseline 非删除账号 8 个且存在 username='admin'（id=1）",
            admin_resp.status_code == 200
            and admin_json.get("code") == 0
            and len(admin_token) > 0
            and users_before == 8
            and admin_row is not None
            and admin_row["id"] == 1
            and admin_row["username"] == "admin",
            f"status={admin_resp.status_code} users_before={users_before} admin_row={admin_row}",
        )
        headers = {"Authorization": f"Bearer {admin_token}"}

        # ---- ① username = "admin" ----
        body_dup = {
            "username": "admin",
            "realName": "重复用户",
            "accountType": "personal",
            "staffId": 2,
            "roleIds": [1],
            "password": "Test@1234",
        }
        resp_dup = client.post("/users", json=body_dup, headers=headers)
        json_dup = resp_dup.json() if resp_dup.content else {}
        rec.note(
            "① POST /api/v1/users username='admin'",
            f"- 请求 body：`{json.dumps(body_dup, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp_dup.status_code}\n```json\n{json.dumps(json_dup, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "① 用户名重复：HTTP 409 / code=40902 / message='该用户名已存在' / data=null",
            resp_dup.status_code == 409
            and json_dup.get("code") == 40902
            and json_dup.get("message") == "该用户名已存在"
            and json_dup.get("data") is None,
            f"status={resp_dup.status_code} body={resp_dup.text[:400]}",
        )

        # ---- ② username = " admin " ----
        body_trim = {
            "username": " admin ",
            "realName": "重复用户",
            "accountType": "personal",
            "staffId": 2,
            "roleIds": [1],
            "password": "Test@1234",
        }
        resp_trim = client.post("/users", json=body_trim, headers=headers)
        json_trim = resp_trim.json() if resp_trim.content else {}
        rec.note(
            "② POST /api/v1/users username=' admin '（首尾空白）",
            f"- 请求 body：`{json.dumps(body_trim, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp_trim.status_code}\n```json\n{json.dumps(json_trim, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "② trim 后仍重复：HTTP 409 / code=40902 / message='该用户名已存在' / data=null",
            resp_trim.status_code == 409
            and json_trim.get("code") == 40902
            and json_trim.get("message") == "该用户名已存在"
            and json_trim.get("data") is None,
            f"status={resp_trim.status_code} body={resp_trim.text[:400]}",
        )

        # ---- ③ username = "   " ----
        body_blank = {
            "username": "   ",
            "realName": "重复用户",
            "accountType": "personal",
            "staffId": 2,
            "roleIds": [1],
            "password": "Test@1234",
        }
        resp_blank = client.post("/users", json=body_blank, headers=headers)
        json_blank = resp_blank.json() if resp_blank.content else {}
        rec.note(
            "③ POST /api/v1/users username='   '（全空白）",
            f"- 请求 body：`{json.dumps(body_blank, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp_blank.status_code}\n```json\n{json.dumps(json_blank, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "③ 空白用户名：HTTP 400 / code=40001 / message='参数校验失败：用户名不能为空' / data=null",
            resp_blank.status_code == 400
            and json_blank.get("code") == 40001
            and json_blank.get("message") == "参数校验失败：用户名不能为空"
            and json_blank.get("data") is None,
            f"status={resp_blank.status_code} body={resp_blank.text[:400]}",
        )

        # ---- ④ admin 仍可登录 ----
        login_resp = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        login_json = login_resp.json() if login_resp.content else {}
        rec.note(
            "④ admin 以 Admin@123 登录",
            f"- 响应：HTTP {login_resp.status_code} / code={login_json.get('code')} / token 非空={bool((login_json.get('data') or {}).get('token'))}",
        )
        rec.check(
            "④ admin 登录仍 HTTP 200 / code=0",
            login_resp.status_code == 200 and login_json.get("code") == 0,
            f"status={login_resp.status_code} body={login_resp.text[:300]}",
        )

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM user")
            users_total_after = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM user WHERE deleted_at IS NULL")
            users_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM user")
            max_user_after = cur.fetchone()["m"]
            cur.execute("SELECT COUNT(*) AS c FROM user_role")
            user_role_after = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_after = cur.fetchone()["m"]
            cur.execute("SELECT COUNT(*) AS c FROM user WHERE real_name=%s", ("重复用户",))
            dup_name_count = cur.fetchone()["c"]
        rec.note(
            "数据库计数前后对比",
            f"- user 总数：{users_total_before} -> {users_total_after}，非删除：{users_before} -> {users_after}，最大 id：{max_user_before} -> {max_user_after}\n"
            f"- user_role 总数：{user_role_before} -> {user_role_after}\n"
            f"- system_log 总数/最大 id：{log_count_before}/{log_max_before} -> {log_count_after}/{log_max_after}\n"
            f"- real_name='重复用户' 的 user 行数：{dup_name_count}",
        )
        rec.check(
            "DB：user 总数、非删除数与最大 id 均不变",
            users_total_after == users_total_before
            and users_after == users_before
            and max_user_after == max_user_before,
            f"total={users_total_before}->{users_total_after} alive={users_before}->{users_after} max={max_user_before}->{max_user_after}",
        )
        rec.check(
            "DB：user_role 总数不变，未创建 real_name='重复用户' 的新账号",
            user_role_after == user_role_before and dup_name_count == 0,
            f"user_role={user_role_before}->{user_role_after} dup_name_count={dup_name_count}",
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

    assert rec.failed == 0, f"TC-07-03(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
