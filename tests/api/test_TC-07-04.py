r"""TC-07-04 区域重复岗位账号（API）：区域已有启用岗位账号时新增岗位账号
返回 409/40904，原岗位账号与区域占用关系不变，不落库、不写日志。

断言来源：openspec/specs/account-management/spec.md「岗位账号新增与区域唯一性 / 同区域已有启用岗位账号返回 40904」、
docs/course/测试用例表.md TC-07-04。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-07-04.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-07-04_{RUN_TS}.md"
TEMP_USERNAME = f"tc0704_post_{RUN_TS}"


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
            f"# TC-07-04 执行报告（API） {RUN_TS}",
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


def test_TC_07_04_post_area_conflict():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-07-04.py -q"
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
            cur.execute(
                "SELECT id, username, account_type, area_id, status, deleted_at FROM user WHERE id=3"
            )
            post_lab_before = cur.fetchone()
            cur.execute(
                "SELECT COUNT(*) AS c FROM user WHERE account_type='post' AND area_id=2 "
                "AND status=1 AND deleted_at IS NULL"
            )
            area2_post_before = cur.fetchone()["c"]

        admin_resp = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        admin_json = admin_resp.json() if admin_resp.content else {}
        admin_token = (admin_json.get("data") or {}).get("token") or ""
        rec.note(
            "前置：admin 登录与基线计数",
            f"- admin 登录 HTTP {admin_resp.status_code} / code={admin_json.get('code')} / token 非空={bool(admin_token)}\n"
            f"- user 总数：{users_total_before}，非删除：{users_before}，最大 id：{max_user_before}，user_role 总数：{user_role_before}\n"
            f"- system_log 总数/最大 id：{log_count_before}/{log_max_before}\n"
            f"- post-lab（id=3）：`{post_lab_before}`；区域 2 启用岗位账号数：{area2_post_before}",
        )
        rec.check(
            "前置：admin 登录成功；baseline 区域 2 已有启用岗位账号 post-lab（id=3、status=1、deleted_at IS NULL、area_id=2）",
            admin_resp.status_code == 200
            and admin_json.get("code") == 0
            and len(admin_token) > 0
            and users_before == 8
            and post_lab_before is not None
            and post_lab_before["username"] == "post-lab"
            and post_lab_before["account_type"] == "post"
            and post_lab_before["area_id"] == 2
            and post_lab_before["status"] == 1
            and post_lab_before["deleted_at"] is None
            and area2_post_before == 1,
            f"status={admin_resp.status_code} users_before={users_before} post_lab={post_lab_before} area2={area2_post_before}",
        )

        create_body = {
            "username": TEMP_USERNAME,
            "realName": "新点位保安亭",
            "accountType": "post",
            "areaId": 2,
            "dept": "保卫处 · 安保一队",
            "roleIds": [2],
            "password": "Post@123",
        }
        resp = client.post(
            "/users", json=create_body, headers={"Authorization": f"Bearer {admin_token}"}
        )
        resp_json = resp.json() if resp.content else {}
        rec.note(
            "POST /api/v1/users 在区域 2 新增岗位账号",
            f"- 请求 body：`{json.dumps(create_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp.status_code}\n```json\n{json.dumps(resp_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "同区域已有岗位账号：HTTP 409 / code=40904 / message='该区域已有岗位账号' / data=null",
            resp.status_code == 409
            and resp_json.get("code") == 40904
            and resp_json.get("message") == "该区域已有岗位账号"
            and resp_json.get("data") is None,
            f"status={resp.status_code} body={resp.text[:400]}",
        )

        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM user")
            users_total_after = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM user WHERE deleted_at IS NULL")
            users_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM user")
            max_user_after = cur.fetchone()["m"]
            cur.execute("SELECT COUNT(*) AS c FROM user WHERE username=%s", (TEMP_USERNAME,))
            temp_user_count = cur.fetchone()["c"]
            cur.execute(
                "SELECT id, username, account_type, area_id, status, deleted_at FROM user WHERE id=3"
            )
            post_lab_after = cur.fetchone()
            cur.execute(
                "SELECT COUNT(*) AS c FROM user WHERE account_type='post' AND area_id=2 "
                "AND status=1 AND deleted_at IS NULL"
            )
            area2_post_after = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM user_role")
            user_role_after = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_after = cur.fetchone()["m"]
        rec.note(
            "数据库计数前后对比",
            f"- user 总数：{users_total_before} -> {users_total_after}，非删除：{users_before} -> {users_after}，最大 id：{max_user_before} -> {max_user_after}\n"
            f"- 按测试用户名查账号数：{temp_user_count}\n"
            f"- post-lab 前后：`{post_lab_before}` -> `{post_lab_after}`\n"
            f"- 区域 2 启用岗位账号数：{area2_post_before} -> {area2_post_after}\n"
            f"- user_role 总数：{user_role_before} -> {user_role_after}\n"
            f"- system_log 总数/最大 id：{log_count_before}/{log_max_before} -> {log_count_after}/{log_max_after}",
        )
        rec.check(
            "DB：user 总数、非删除数与最大 id 均不变，不存在 username 为测试用户名的账号",
            users_total_after == users_total_before
            and users_after == users_before
            and max_user_after == max_user_before
            and temp_user_count == 0,
            f"total={users_total_before}->{users_total_after} alive={users_before}->{users_after} max={max_user_before}->{max_user_after} temp={temp_user_count}",
        )
        rec.check(
            "DB：post-lab 仍 status=1、deleted_at IS NULL、area_id=2；区域 2 启用岗位账号仍恰 1 个",
            post_lab_after is not None
            and post_lab_after["status"] == 1
            and post_lab_after["deleted_at"] is None
            and post_lab_after["area_id"] == 2
            and area2_post_after == 1,
            f"post_lab_after={post_lab_after} area2={area2_post_after}",
        )
        rec.check(
            "DB：user_role 总数不变；system_log 总数与最大 id 不变（失败请求不写成功日志）",
            user_role_after == user_role_before
            and log_count_after == log_count_before
            and log_max_after == log_max_before,
            f"user_role={user_role_before}->{user_role_after} log={log_count_before}->{log_count_after} max={log_max_before}->{log_max_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-07-04(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
