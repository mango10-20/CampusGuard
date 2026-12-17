r"""TC-07-02 新增岗位账号（API）：先停用 post-fire 空出区域 5，再新增岗位账号，
验证绑定 area_id、不绑自然人、写 user.create 日志、登录 needSelectStaff=true。

断言来源：openspec/specs/account-management/spec.md「岗位账号新增与区域唯一性 / 新增岗位账号成功、
已有岗位账号停用后可在同区域新建」、docs/04-接口契约.md §3、docs/course/测试用例表.md TC-07-02。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-07-02.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-07-02_{RUN_TS}.md"
TEMP_USERNAME = f"tc0702_post_{RUN_TS}"
TEMP_PASSWORD = "Post@123"
POST_FIRE_ID = 6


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
            f"# TC-07-02 执行报告（API） {RUN_TS}",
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


def test_TC_07_02_create_post_account():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-07-02.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    new_id = None
    log_max_before = 0
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM user WHERE deleted_at IS NULL")
            users_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM user")
            max_user_before = cur.fetchone()["m"]
            cur.execute("SELECT COUNT(*) AS c FROM user_role")
            roles_before = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_before = cur.fetchone()["m"]
            cur.execute("SELECT id, username, account_type, area_id, status FROM user WHERE id=%s", (POST_FIRE_ID,))
            post_fire_before = cur.fetchone()

        admin_resp = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        admin_json = admin_resp.json() if admin_resp.content else {}
        admin_token = (admin_json.get("data") or {}).get("token") or ""
        roles_resp = client.get("/roles", headers={"Authorization": f"Bearer {admin_token}"})
        roles_json = roles_resp.json() if roles_resp.content else {}
        guard_role = next((r for r in (roles_json.get("data") or []) if r.get("code") == "guard"), None)
        guard_perms = guard_role.get("permissions") if guard_role else None
        rec.note(
            "前置：admin 登录、基线计数与 guard 角色",
            f"- admin 登录 HTTP {admin_resp.status_code} / code={admin_json.get('code')} / token 非空={bool(admin_token)}\n"
            f"- 非删除 user 数：{users_before}，最大 user.id：{max_user_before}，user_role 总数：{roles_before}，system_log 总数/最大 id：{log_count_before}/{log_max_before}\n"
            f"- post-fire：`{json.dumps(post_fire_before, ensure_ascii=False, default=str)}`\n"
            f"- guard 角色权限点：{json.dumps(guard_perms, ensure_ascii=False)}",
        )
        rec.check(
            "前置：admin 登录成功；post-fire(id=6) 占用区域 5 且启用；guard 权限点 6 项",
            admin_resp.status_code == 200
            and admin_json.get("code") == 0
            and len(admin_token) > 0
            and post_fire_before is not None
            and post_fire_before["username"] == "post-fire"
            and post_fire_before["account_type"] == "post"
            and post_fire_before["area_id"] == 5
            and post_fire_before["status"] == 1
            and isinstance(guard_perms, list)
            and len(guard_perms) == 6
            and users_before == 8,
            f"status={admin_resp.status_code} post_fire={post_fire_before} guard_perms={guard_perms} users_before={users_before}",
        )

        # ---- 停用 post-fire 空出区域 5 ----
        patch_resp = client.patch(
            f"/users/{POST_FIRE_ID}/status",
            json={"status": 0},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        patch_json = patch_resp.json() if patch_resp.content else {}
        rec.note(
            "前置：停用 post-fire 空出区域 5",
            f"- 请求：`PATCH {BASE}/users/6/status` body=`{{\"status\":0}}`\n"
            f"- 响应：HTTP {patch_resp.status_code}\n```json\n{json.dumps(patch_json, ensure_ascii=False, indent=2)}\n```",
        )
        with conn.cursor() as cur:
            cur.execute("SELECT status FROM user WHERE id=%s", (POST_FIRE_ID,))
            pf_status = cur.fetchone()["status"]
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_after_disable = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_after_disable = cur.fetchone()["m"]
        rec.check(
            "前置：PATCH 停用 HTTP 200 / code=0 / data.status=0，DB post-fire.status=0",
            patch_resp.status_code == 200
            and patch_json.get("code") == 0
            and (patch_json.get("data") or {}).get("status") == 0
            and pf_status == 0,
            f"status={patch_resp.status_code} body={patch_resp.text[:300]} pf_status={pf_status}",
        )

        # ---- 新增岗位账号 ----
        create_body = {
            "username": TEMP_USERNAME,
            "realName": "新点位保安亭",
            "accountType": "post",
            "areaId": 5,
            "dept": "保卫处 · 安保一队",
            "roleIds": [2],
            "password": TEMP_PASSWORD,
        }
        create_resp = client.post(
            "/users", json=create_body, headers={"Authorization": f"Bearer {admin_token}"}
        )
        create_json = create_resp.json() if create_resp.content else {}
        data = create_json.get("data") or {}
        new_id = data.get("id")
        rec.note(
            "① POST /api/v1/users 新增岗位账号",
            f"- 请求 body：`{json.dumps(create_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {create_resp.status_code}\n```json\n{json.dumps(create_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "① HTTP 200 / code=0 / message='ok'，data.id 为正整数且 > 基线最大 id",
            create_resp.status_code == 200
            and create_json.get("code") == 0
            and create_json.get("message") == "ok"
            and isinstance(new_id, int)
            and new_id > max_user_before,
            f"status={create_resp.status_code} body={create_resp.text[:400]}",
        )
        rec.check(
            "① accountType='post'、areaId=5、areaName='消防通道'、staffId=null、staffName=null",
            data.get("username") == TEMP_USERNAME
            and data.get("realName") == "新点位保安亭"
            and data.get("accountType") == "post"
            and data.get("areaId") == 5
            and data.get("areaName") == "消防通道"
            and data.get("staffId") is None
            and data.get("staffName") is None,
            f"data={json.dumps(data, ensure_ascii=False)[:500]}",
        )
        rec.check(
            "① roles=['guard']、roleIds=[2]、status=1、mustChangePwd=false、permissions 等于 guard 6 项权限点",
            data.get("roles") == ["guard"]
            and data.get("roleIds") == [2]
            and data.get("status") == 1
            and data.get("mustChangePwd") is False
            and data.get("permissions") == guard_perms,
            f"roles={data.get('roles')} roleIds={data.get('roleIds')} status={data.get('status')} perms_eq={data.get('permissions') == guard_perms}",
        )

        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, username, real_name, account_type, area_id, staff_id, dept, status, "
                "must_change_pwd, deleted_at, password_hash FROM user WHERE id=%s",
                (new_id,),
            )
            row = cur.fetchone()
            cur.execute("SELECT role_id FROM user_role WHERE user_id=%s ORDER BY role_id", (new_id,))
            ur = [r["role_id"] for r in cur.fetchall()]
            cur.execute(
                "SELECT id, user_id, module, action, target_type, target_id, success, detail "
                "FROM system_log WHERE action='user.create' AND target_id=%s ORDER BY id DESC LIMIT 1",
                (str(new_id),),
            )
            log_row = cur.fetchone()
            cur.execute(
                "SELECT COUNT(*) AS c FROM user WHERE account_type='post' AND area_id=5 "
                "AND status=1 AND deleted_at IS NULL"
            )
            area5_posts = cur.fetchone()["c"]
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
            f"- password_hash 前缀=`{row['password_hash'][:7]}`，bcrypt(Post@123)={hash_ok}\n"
            f"- user_role.role_id={ur}，区域 5 启用岗位账号数={area5_posts}\n"
            f"- user.create 日志：`{json.dumps(log_row, ensure_ascii=False, default=str)}`（detail 解析={detail_parsed}）\n"
            f"- system_log 总数/最大 id（停用后/建岗后）：{log_count_after_disable}/{log_max_after_disable} -> {log_count_after}/{log_max_after}",
        )
        rec.check(
            "① DB user 行：post/area_id=5/staff_id IS NULL/status=1/must_change_pwd=0/deleted_at IS NULL，password_hash bcrypt",
            row is not None
            and row["username"] == TEMP_USERNAME
            and row["real_name"] == "新点位保安亭"
            and row["account_type"] == "post"
            and row["area_id"] == 5
            and row["staff_id"] is None
            and row["dept"] == "保卫处 · 安保一队"
            and row["status"] == 1
            and row["must_change_pwd"] == 0
            and row["deleted_at"] is None
            and row["password_hash"].startswith("$2b$")
            and row["password_hash"] != TEMP_PASSWORD
            and hash_ok,
            f"row={row} hash_ok={hash_ok}",
        )
        rec.check(
            "① user_role 仅 1 行 role_id=2；区域 5 启用岗位账号恰 1 个（新账号）；post-fire.status=0",
            ur == [2] and area5_posts == 1 and pf_status == 0,
            f"ur={ur} area5_posts={area5_posts} pf_status={pf_status}",
        )
        rec.check(
            "① system_log 新增 1 行 module='account' / action='user.create' / target_type='user' / target_id=str(new_id) / success=1",
            log_count_after == log_count_after_disable + 1
            and log_max_after > log_max_after_disable
            and log_row is not None
            and log_row["module"] == "account"
            and log_row["action"] == "user.create"
            and log_row["user_id"] == 1
            and log_row["target_type"] == "user"
            and log_row["target_id"] == str(new_id)
            and log_row["success"] == 1,
            f"count={log_count_after_disable}->{log_count_after} max={log_max_after_disable}->{log_max_after} log={log_row}",
        )
        rec.check(
            "① user.create 日志 detail 含 accountType='post'、roleIds=[2]，且全文不含明文 Post@123",
            isinstance(detail_parsed, dict)
            and detail_parsed.get("accountType") == "post"
            and detail_parsed.get("roleIds") == [2]
            and TEMP_PASSWORD not in json.dumps(log_row, ensure_ascii=False, default=str),
            f"detail={detail_parsed} log={log_row}",
        )

        # ---- 新岗位账号登录 ----
        login_body = {"username": TEMP_USERNAME, "password": TEMP_PASSWORD}
        login_resp = client.post("/auth/login", json=login_body)
        login_json = login_resp.json() if login_resp.content else {}
        login_data = login_json.get("data") or {}
        login_user = login_data.get("user") or {}
        rec.note(
            "① 新岗位账号登录",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(login_body)}`\n"
            f"- 响应：HTTP {login_resp.status_code}\n```json\n{json.dumps(login_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "① 登录 HTTP 200 / code=0 / needSelectStaff=true / staffId=null / areaId=5 / accountType=post / roles=['guard']",
            login_resp.status_code == 200
            and login_json.get("code") == 0
            and isinstance(login_data.get("token"), str)
            and len(login_data.get("token")) > 0
            and login_user.get("username") == TEMP_USERNAME
            and login_user.get("accountType") == "post"
            and login_user.get("needSelectStaff") is True
            and login_user.get("staffId") is None
            and login_user.get("areaId") == 5
            and login_user.get("roles") == ["guard"],
            f"status={login_resp.status_code} body={login_resp.text[:500]}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            try:
                with conn.cursor() as cur:
                    # 清理本用例新增的日志、角色关联、账号，并恢复 post-fire 启用
                    cur.execute("DELETE FROM system_log WHERE id > %s", (log_max_before,))
                    cur.execute("SELECT id FROM user WHERE username=%s", (TEMP_USERNAME,))
                    ids = [r["id"] for r in cur.fetchall()]
                    if new_id is not None and new_id not in ids:
                        ids.append(new_id)
                    for uid in ids:
                        cur.execute("DELETE FROM user_role WHERE user_id=%s", (uid,))
                        cur.execute("DELETE FROM user WHERE id=%s", (uid,))
                    cur.execute("UPDATE user SET status=1 WHERE id=%s", (POST_FIRE_ID,))
                    cur.execute("SELECT COUNT(*) AS c FROM system_log")
                    log_count_after_cleanup = cur.fetchone()["c"]
                    cur.execute("SELECT COUNT(*) AS c FROM user WHERE deleted_at IS NULL")
                    users_after_cleanup = cur.fetchone()["c"]
                    cur.execute("SELECT status FROM user WHERE id=%s", (POST_FIRE_ID,))
                    pf_status_after = cur.fetchone()["status"]
                rec.check(
                    "收尾：清理新增日志/账号并恢复 post-fire 启用，日志总数与非删除账号数回到基线",
                    log_count_after_cleanup == log_count_before
                    and users_after_cleanup == users_before
                    and pf_status_after == 1,
                    f"log={log_count_before}->{log_count_after_cleanup} users={users_before}->{users_after_cleanup} pf_status={pf_status_after}",
                )
            except Exception:
                pass
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-07-02(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
