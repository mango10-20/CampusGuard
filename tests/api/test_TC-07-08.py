r"""TC-07-08 无权限访问（API）：viewer 账号访问账号管理 8 个接口全部 403/40301，
岗位账号 post-lab（guard）抽验 GET/POST /users 同样 403/40301，数据与日志不变。

断言来源：openspec/specs/account-management/spec.md「账号列表扩展与账号详情 / 不存在或已删除账号与权限边界」
「个人账号新增 / 无管理权限」「重置密码 / 权限边界」「账号逻辑删除 / 无权限与不存在」「角色字典查询 / 无权限与未登录」、
docs/course/测试用例表.md TC-07-08。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-07-08.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-07-08_{RUN_TS}.md"
TEMP_USERNAME = f"tc0708_viewer_{RUN_TS}"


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
            f"# TC-07-08 执行报告（API） {RUN_TS}",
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


def test_TC_07_08_forbidden_access():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-07-08.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    temp_id = None
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM user WHERE deleted_at IS NULL")
            users_before = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_base = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_base = cur.fetchone()["m"]

        admin_resp = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        admin_json = admin_resp.json() if admin_resp.content else {}
        admin_token = (admin_json.get("data") or {}).get("token") or ""
        admin_headers = {"Authorization": f"Bearer {admin_token}"}
        rec.note(
            "前置：admin 登录与基线计数",
            f"- admin 登录 HTTP {admin_resp.status_code} / code={admin_json.get('code')} / token 非空={bool(admin_token)}\n"
            f"- 非删除 user 数：{users_before}，system_log 总数/最大 id：{log_count_base}/{log_max_base}",
        )
        rec.check(
            "前置：admin 登录成功，baseline 非删除账号 8 个",
            admin_resp.status_code == 200
            and admin_json.get("code") == 0
            and len(admin_token) > 0
            and users_before == 8,
            f"status={admin_resp.status_code} users_before={users_before}",
        )

        # ---- 创建临时 viewer 账号 ----
        create_body = {
            "username": TEMP_USERNAME,
            "realName": "越权测试查看",
            "accountType": "personal",
            "staffId": 2,
            "roleIds": [3],
            "password": "Viewer@1234",
        }
        create_resp = client.post("/users", json=create_body, headers=admin_headers)
        create_json = create_resp.json() if create_resp.content else {}
        temp_id = (create_json.get("data") or {}).get("id")
        rec.note(
            "前置：创建临时 viewer 账号",
            f"- 响应：HTTP {create_resp.status_code} / code={create_json.get('code')} / data.id={temp_id}",
        )
        rec.check(
            "前置：创建临时 viewer 账号成功（HTTP 200 / code=0 / id 为正整数）",
            create_resp.status_code == 200
            and create_json.get("code") == 0
            and isinstance(temp_id, int),
            f"status={create_resp.status_code} body={create_resp.text[:300]}",
        )

        # ---- 记录失败请求前的 DB 快照 ----
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM user WHERE deleted_at IS NULL")
            users_snap = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM user")
            users_total_snap = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM user")
            max_user_snap = cur.fetchone()["m"]
            cur.execute("SELECT id, status, deleted_at, password_hash FROM user WHERE id=1")
            admin_before = cur.fetchone()
            cur.execute("SELECT id, username, status, deleted_at FROM user WHERE id=2")
            post_teach_before = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_before = cur.fetchone()["m"]

        # ---- viewer 登录 ----
        viewer_resp = client.post("/auth/login", json={"username": TEMP_USERNAME, "password": "Viewer@1234"})
        viewer_json = viewer_resp.json() if viewer_resp.content else {}
        viewer_data = viewer_json.get("data") or {}
        viewer_token = viewer_data.get("token") or ""
        viewer_user = viewer_data.get("user") or {}
        rec.note(
            "前置：viewer 登录",
            f"- 响应：HTTP {viewer_resp.status_code} / code={viewer_json.get('code')} / roles={viewer_user.get('roles')} / permissions={viewer_user.get('permissions')}",
        )
        rec.check(
            "前置：viewer 账号登录成功，角色 viewer 权限点仅 ['event:view','stat:view']",
            viewer_resp.status_code == 200
            and viewer_json.get("code") == 0
            and len(viewer_token) > 0
            and viewer_user.get("roles") == ["viewer"]
            and viewer_user.get("permissions") == ["event:view", "stat:view"],
            f"status={viewer_resp.status_code} body={viewer_resp.text[:400]}",
        )
        viewer_headers = {"Authorization": f"Bearer {viewer_token}"}

        # ---- viewer 依次请求 8 个接口 ----
        should_not_create_body = {
            "username": "tc0708_should_not_create",
            "realName": "越权新增",
            "accountType": "personal",
            "staffId": 2,
            "roleIds": [3],
            "password": "Test@1234",
        }
        viewer_cases = [
            ("①", "GET /api/v1/users", lambda: client.get("/users", headers=viewer_headers)),
            ("②", "GET /api/v1/users/1", lambda: client.get("/users/1", headers=viewer_headers)),
            ("③", "GET /api/v1/roles", lambda: client.get("/roles", headers=viewer_headers)),
            ("④", "POST /api/v1/users",
             lambda: client.post("/users", json=should_not_create_body, headers=viewer_headers)),
            ("⑤", "PUT /api/v1/users/1",
             lambda: client.put("/users/1", json={"realName": "越权修改", "staffId": 1, "roleIds": [1]}, headers=viewer_headers)),
            ("⑥", "PATCH /api/v1/users/1/status",
             lambda: client.patch("/users/1/status", json={"status": 0}, headers=viewer_headers)),
            ("⑦", "POST /api/v1/users/1/reset-password",
             lambda: client.post("/users/1/reset-password", headers=viewer_headers)),
            ("⑧", "DELETE /api/v1/users/2",
             lambda: client.delete("/users/2", headers=viewer_headers)),
        ]
        viewer_results = []
        for tag, label, fn in viewer_cases:
            r = fn()
            j = r.json() if r.content else {}
            viewer_results.append((tag, label, r.status_code, j))
        rec.note(
            "viewer 访问账号管理接口 ①–⑧",
            "\n".join(
                f"- {tag} `{label}`：HTTP {st} / code={j.get('code')} / message={j.get('message')} / data={j.get('data')}"
                for tag, label, st, j in viewer_results
            ),
        )
        for tag, label, st, j in viewer_results:
            rec.check(
                f"{tag} viewer {label}：HTTP 403 / code=40301 / message='无该操作权限' / data=null",
                st == 403
                and j.get("code") == 40301
                and j.get("message") == "无该操作权限"
                and j.get("data") is None,
                f"status={st} body={json.dumps(j, ensure_ascii=False)[:300]}",
            )

        # ---- post-lab 抽验 ----
        guard_resp = client.post("/auth/login", json={"username": "post-lab", "password": "Post@123"})
        guard_json = guard_resp.json() if guard_resp.content else {}
        guard_token = (guard_json.get("data") or {}).get("token") or ""
        guard_headers = {"Authorization": f"Bearer {guard_token}"}
        guard_get = client.get("/users", headers=guard_headers)
        guard_get_json = guard_get.json() if guard_get.content else {}
        guard_post_body = {
            "username": "tc0708_guard_should_not_create",
            "realName": "越权新增",
            "accountType": "personal",
            "staffId": 2,
            "roleIds": [3],
            "password": "Test@1234",
        }
        guard_post = client.post("/users", json=guard_post_body, headers=guard_headers)
        guard_post_json = guard_post.json() if guard_post.content else {}
        rec.note(
            "post-lab（guard）抽验 GET/POST /users",
            f"- post-lab 登录 HTTP {guard_resp.status_code} / code={guard_json.get('code')} / roles={(guard_json.get('data') or {}).get('user', {}).get('roles')}\n"
            f"- GET /api/v1/users：HTTP {guard_get.status_code} / code={guard_get_json.get('code')} / message={guard_get_json.get('message')} / data={guard_get_json.get('data')}\n"
            f"- POST /api/v1/users：HTTP {guard_post.status_code} / code={guard_post_json.get('code')} / message={guard_post_json.get('message')} / data={guard_post_json.get('data')}",
        )
        rec.check(
            "⑨ post-lab 登录成功（角色 guard），GET /users 与 POST /users 均 HTTP 403 / code=40301 / message='无该操作权限' / data=null",
            guard_resp.status_code == 200
            and guard_json.get("code") == 0
            and len(guard_token) > 0
            and (guard_json.get("data") or {}).get("user", {}).get("roles") == ["guard"]
            and guard_get.status_code == 403
            and guard_get_json.get("code") == 40301
            and guard_get_json.get("message") == "无该操作权限"
            and guard_get_json.get("data") is None
            and guard_post.status_code == 403
            and guard_post_json.get("code") == 40301
            and guard_post_json.get("message") == "无该操作权限"
            and guard_post_json.get("data") is None,
            f"guard_login={guard_resp.status_code} get={guard_get.status_code}/{guard_get_json.get('code')} post={guard_post.status_code}/{guard_post_json.get('code')}",
        )

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM user WHERE deleted_at IS NULL")
            users_after = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM user")
            users_total_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM user")
            max_user_after = cur.fetchone()["m"]
            cur.execute("SELECT COUNT(*) AS c FROM user WHERE username IN (%s, %s)", ("tc0708_should_not_create", "tc0708_guard_should_not_create"))
            forged_users = cur.fetchone()["c"]
            cur.execute("SELECT id, status, deleted_at, password_hash FROM user WHERE id=1")
            admin_after = cur.fetchone()
            cur.execute("SELECT id, username, status, deleted_at FROM user WHERE id=2")
            post_teach_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_after = cur.fetchone()["m"]
        rec.note(
            "数据库前后对比（相对失败请求前快照）",
            f"- user 非删除/总数/最大 id：{users_snap}/{users_total_snap}/{max_user_snap} -> {users_after}/{users_total_after}/{max_user_after}\n"
            f"- 越权新增用户名命中数：{forged_users}\n"
            f"- admin（id=1）password_hash 不变={admin_before['password_hash'] == admin_after['password_hash']}，status={admin_after['status']}，deleted_at={admin_after['deleted_at']}\n"
            f"- post-teach（id=2）前后：`{post_teach_before}` -> `{post_teach_after}`\n"
            f"- system_log 总数/最大 id：{log_count_before}/{log_max_before} -> {log_count_after}/{log_max_after}",
        )
        rec.check(
            "DB：user 非删除数、总数与最大 id 不变，未创建 tc0708_should_not_create / tc0708_guard_should_not_create",
            users_after == users_snap
            and users_total_after == users_total_snap
            and max_user_after == max_user_snap
            and forged_users == 0,
            f"alive={users_snap}->{users_after} total={users_total_snap}->{users_total_after} max={max_user_snap}->{max_user_after} forged={forged_users}",
        )
        rec.check(
            "DB：admin 的 password_hash 不变、status=1、deleted_at IS NULL；post-teach（id=2）未删除且 status=1",
            admin_before["password_hash"] == admin_after["password_hash"]
            and admin_after["status"] == 1
            and admin_after["deleted_at"] is None
            and post_teach_after is not None
            and post_teach_after["status"] == 1
            and post_teach_after["deleted_at"] is None,
            f"admin_hash_same={admin_before['password_hash'] == admin_after['password_hash']} admin_status={admin_after['status']} post_teach={post_teach_after}",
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
                    log_count_cleanup = cur.fetchone()["c"]
                    cur.execute("SELECT COUNT(*) AS c FROM user WHERE deleted_at IS NULL")
                    users_cleanup = cur.fetchone()["c"]
                rec.check(
                    "收尾：清理临时 viewer 账号后 system_log 总数与非删除账号数恢复执行前",
                    log_count_cleanup == log_count_base and users_cleanup == users_before,
                    f"log={log_count_base}->{log_count_cleanup} users={users_before}->{users_cleanup}",
                )
            except Exception:
                pass
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-07-08(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
