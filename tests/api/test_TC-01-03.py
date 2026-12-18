r"""TC-01-03 查看账号登录（API 部分）：临时 viewer 个人账号登录，验证账号类型、角色与权限点。

断言来源：openspec/specs/web-shell/spec.md「仅查看权限的账号菜单最少」、
openspec/specs/account-management/spec.md「角色字典查询」「个人账号新增」、
docs/course/测试用例表.md TC-01-03。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-01-03.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-01-03_{RUN_TS}.md"
TEMP_USERNAME = f"viewer_tc0103_{RUN_TS}"
TEMP_PASSWORD = "Viewer@1234"
VIEWER_PERMISSIONS = ["event:view", "stat:view"]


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
            f"# TC-01-03 执行报告（API） {RUN_TS}",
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
    data = resp.json() if resp.content else {}
    return resp, data, body


def test_TC_01_03_viewer_login_api():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-01-03.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    temp_id = None
    log_count_before = 0
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM user WHERE deleted_at IS NULL")
            users_before = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM user")
            users_total_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM user")
            max_user_before = cur.fetchone()["m"]
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            max_log_before = cur.fetchone()["m"]

        admin_resp, admin_json, admin_body = _login(client, "admin", "Admin@123")
        admin_token = (admin_json.get("data") or {}).get("token") or ""
        rec.note(
            "前置：admin 登录与基线计数",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(admin_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {admin_resp.status_code} / code={admin_json.get('code')}\n"
            f"- 非删除 user 数：{users_before}，user 总行数：{users_total_before}，最大 user.id：{max_user_before}\n"
            f"- system_log 总数：{log_count_before}，最大 id：{max_log_before}",
        )
        rec.check(
            "前置：admin 登录成功且 token 非空",
            admin_resp.status_code == 200 and admin_json.get("code") == 0 and len(admin_token) > 0,
            f"status={admin_resp.status_code} body={admin_resp.text[:300]}",
        )
        rec.check(
            "前置：baseline 非删除账号为 8 个且无 viewer 账号",
            users_before == 8,
            f"users_before={users_before}",
        )
        roles_resp = client.get("/roles", headers={"Authorization": f"Bearer {admin_token}"})
        roles_json = roles_resp.json() if roles_resp.content else {}
        roles = roles_json.get("data") or []
        viewer_role = next((r for r in roles if r.get("code") == "viewer"), None)
        rec.note(
            "前置：GET /roles 角色字典",
            f"- 响应：HTTP {roles_resp.status_code}\n```json\n{json.dumps(roles_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "前置：viewer 角色 id=3 且权限点恰为 [event:view, stat:view]",
            viewer_role is not None
            and viewer_role.get("id") == 3
            and viewer_role.get("permissions") == VIEWER_PERMISSIONS,
            f"viewer_role={viewer_role}",
        )

        # ---- 创建临时 viewer 账号 ----
        create_body = {
            "username": TEMP_USERNAME,
            "realName": "普通查看",
            "accountType": "personal",
            "staffId": 2,
            "roleIds": [3],
            "password": TEMP_PASSWORD,
        }
        create_resp = client.post(
            "/users", json=create_body, headers={"Authorization": f"Bearer {admin_token}"}
        )
        create_json = create_resp.json() if create_resp.content else {}
        create_data = create_json.get("data") or {}
        temp_id = create_data.get("id")
        rec.note(
            "① 创建临时 viewer 账号",
            f"- 请求：`POST {BASE}/users` body=`{json.dumps(create_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {create_resp.status_code}\n```json\n{json.dumps(create_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "① 创建临时 viewer 账号 HTTP 200 / code=0 / accountType=personal / roles=['viewer']",
            create_resp.status_code == 200
            and create_json.get("code") == 0
            and isinstance(temp_id, int)
            and temp_id > max_user_before
            and create_data.get("username") == TEMP_USERNAME
            and create_data.get("accountType") == "personal"
            and create_data.get("staffId") == 2
            and create_data.get("areaId") is None
            and create_data.get("status") == 1
            and create_data.get("roles") == ["viewer"]
            and create_data.get("roleIds") == [3]
            and create_data.get("mustChangePwd") is False,
            f"status={create_resp.status_code} body={create_resp.text[:500]}",
        )

        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM user WHERE deleted_at IS NULL")
            users_after_create = cur.fetchone()["c"]
            cur.execute("SELECT id, username, account_type, staff_id, area_id, status, must_change_pwd, deleted_at FROM user WHERE id=%s", (temp_id,))
            temp_row = cur.fetchone()
            cur.execute("SELECT role_id FROM user_role WHERE user_id=%s ORDER BY role_id", (temp_id,))
            temp_roles = [r["role_id"] for r in cur.fetchall()]
        rec.note(
            "① 创建后库记录",
            f"- 非删除 user 数：{users_before} -> {users_after_create}\n"
            f"- user 行：`{json.dumps(temp_row, ensure_ascii=False, default=str)}`\n"
            f"- user_role.role_id：{temp_roles}",
        )
        rec.check(
            "① 创建后非删除账号数 8 -> 9，DB 账号为 personal/staff_id=2/area_id=NULL/status=1/must_change_pwd=0",
            users_after_create == users_before + 1
            and temp_row is not None
            and temp_row["username"] == TEMP_USERNAME
            and temp_row["account_type"] == "personal"
            and temp_row["staff_id"] == 2
            and temp_row["area_id"] is None
            and temp_row["status"] == 1
            and temp_row["must_change_pwd"] == 0
            and temp_row["deleted_at"] is None,
            f"row={temp_row}",
        )
        rec.check(
            "① user_role 仅 1 行 role_id=3（viewer）",
            temp_roles == [3],
            f"roles={temp_roles}",
        )

        # ---- ② 临时 viewer 账号登录 ----
        login_resp, login_json, login_body = _login(client, TEMP_USERNAME, TEMP_PASSWORD)
        login_data = login_json.get("data") or {}
        user = login_data.get("user") or {}
        rec.note(
            "② viewer 账号登录",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(login_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {login_resp.status_code}\n```json\n{json.dumps(login_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "② 登录 HTTP 200 / code=0 / token 非空",
            login_resp.status_code == 200
            and login_json.get("code") == 0
            and isinstance(login_data.get("token"), str)
            and len(login_data.get("token")) > 0,
            f"status={login_resp.status_code} body={login_resp.text[:400]}",
        )
        rec.check(
            "② user.accountType == personal / roles == ['viewer'] / permissions == ['event:view','stat:view']",
            user.get("accountType") == "personal"
            and user.get("roles") == ["viewer"]
            and user.get("permissions") == VIEWER_PERMISSIONS,
            f"user={user}",
        )
        rec.check(
            "② user.needSelectStaff == false / mustChangePwd == false / staffId == 2 / areaId == null",
            user.get("needSelectStaff") is False
            and user.get("mustChangePwd") is False
            and user.get("staffId") == 2
            and user.get("areaId") is None,
            f"user={user}",
        )

        # ---- ③ 收尾 DELETE 临时账号 ----
        del_resp = client.delete(f"/users/{temp_id}", headers={"Authorization": f"Bearer {admin_token}"})
        del_json = del_resp.json() if del_resp.content else {}
        rec.note(
            "③ 清理：DELETE 临时账号",
            f"- 请求：`DELETE {BASE}/users/{temp_id}`\n"
            f"- 响应：HTTP {del_resp.status_code}\n```json\n{json.dumps(del_json, ensure_ascii=False, indent=2)}\n```",
        )
        with conn.cursor() as cur:
            cur.execute("SELECT status, deleted_at FROM user WHERE id=%s", (temp_id,))
            del_row = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM user WHERE deleted_at IS NULL")
            users_after_delete = cur.fetchone()["c"]
        rec.check(
            "③ DELETE 返回 HTTP 200 / code=0 / data=null",
            del_resp.status_code == 200 and del_json.get("code") == 0 and del_json.get("data") is None,
            f"status={del_resp.status_code} body={del_resp.text[:300]}",
        )
        rec.check(
            "③ 临时账号 deleted_at 非空且 status==0，非删除账号数恢复 8",
            del_row is not None and del_row["deleted_at"] is not None and del_row["status"] == 0 and users_after_delete == users_before,
            f"del_row={del_row} users_after_delete={users_after_delete}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            try:
                with conn.cursor() as cur:
                    # 硬清理本用例临时账号及其日志，保持基线计数不变
                    cur.execute("SELECT id FROM user WHERE username=%s", (TEMP_USERNAME,))
                    rows = cur.fetchall()
                    ids = [r["id"] for r in rows]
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
                    log_count_after = cur.fetchone()["c"]
                rec.check(
                    "收尾：清理临时账号后 system_log 总数恢复执行前",
                    log_count_after == log_count_before,
                    f"before={log_count_before} after={log_count_after}",
                )
            except Exception:
                pass
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-01-03(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
