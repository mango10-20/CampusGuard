r"""TC-07-06 删除有关联记录账号（API）：admin 删除被业务记录引用的 post-lab（id=3）
返回 409/40901，账号仍可查询，业务表与日志均不变。

断言来源：openspec/specs/account-management/spec.md「账号逻辑删除 / 存在关联记录的账号删除被拒」、
docs/04-接口契约.md §3、docs/course/测试用例表.md TC-07-06。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-07-06.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-07-06_{RUN_TS}.md"
BIZ_TABLES = ["disposal_task", "event_review", "task_progress", "disposal_feedback"]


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
            f"# TC-07-06 执行报告（API） {RUN_TS}",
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


def _table_stats(cur, table):
    cur.execute(f"SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM {table}")
    return cur.fetchone()


def test_TC_07_06_delete_user_with_refs():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-07-06.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            biz_before = {t: _table_stats(cur, t) for t in BIZ_TABLES}
            log_before = _table_stats(cur, "system_log")
            cur.execute("SELECT COUNT(*) AS c FROM user")
            users_total_before = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM user WHERE deleted_at IS NULL")
            users_before = cur.fetchone()["c"]
            cur.execute("SELECT id, username, status, deleted_at FROM user WHERE id=3")
            post_lab_before = cur.fetchone()
            cur.execute(
                "SELECT (SELECT COUNT(*) FROM disposal_task WHERE assignee_id=3 OR assigner_id=3) AS task, "
                "(SELECT COUNT(*) FROM event_review WHERE reviewer_id=3) AS review, "
                "(SELECT COUNT(*) FROM task_progress WHERE operator_id=3) AS progress, "
                "(SELECT COUNT(*) FROM disposal_feedback WHERE submitter_id=3) AS feedback"
            )
            refs = cur.fetchone()

        admin_resp = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        admin_json = admin_resp.json() if admin_resp.content else {}
        admin_token = (admin_json.get("data") or {}).get("token") or ""
        rec.note(
            "前置：admin 登录与基线计数",
            f"- admin 登录 HTTP {admin_resp.status_code} / code={admin_json.get('code')} / token 非空={bool(admin_token)}\n"
            f"- post-lab（id=3）：`{post_lab_before}`\n"
            f"- post-lab 被引用次数（task/review/progress/feedback）：`{refs}`\n"
            f"- 业务表统计前：`{biz_before}`\n"
            f"- user 总数：{users_total_before}，非删除：{users_before}\n"
            f"- system_log 总数/最大 id：{log_before['c']}/{log_before['m']}",
        )
        rec.check(
            "前置：admin 登录成功；post-lab（id=3）deleted_at IS NULL、status=1 且被业务记录引用",
            admin_resp.status_code == 200
            and admin_json.get("code") == 0
            and len(admin_token) > 0
            and post_lab_before is not None
            and post_lab_before["username"] == "post-lab"
            and post_lab_before["status"] == 1
            and post_lab_before["deleted_at"] is None
            and (refs["task"] + refs["review"] + refs["progress"] + refs["feedback"]) > 0,
            f"status={admin_resp.status_code} post_lab={post_lab_before} refs={refs}",
        )
        headers = {"Authorization": f"Bearer {admin_token}"}

        # ---- DELETE /users/3 ----
        del_resp = client.delete("/users/3", headers=headers)
        del_json = del_resp.json() if del_resp.content else {}
        rec.note(
            "DELETE /api/v1/users/3",
            f"- 响应：HTTP {del_resp.status_code}\n```json\n{json.dumps(del_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "删除被引用账号：HTTP 409 / code=40901 / message='该账号存在关联记录，无法删除，可改为停用' / data=null",
            del_resp.status_code == 409
            and del_json.get("code") == 40901
            and del_json.get("message") == "该账号存在关联记录，无法删除，可改为停用"
            and "关联记录" in (del_json.get("message") or "")
            and "可改为停用" in (del_json.get("message") or "")
            and del_json.get("data") is None,
            f"status={del_resp.status_code} body={del_resp.text[:400]}",
        )

        # ---- GET /users/3 ----
        get_resp = client.get("/users/3", headers=headers)
        get_json = get_resp.json() if get_resp.content else {}
        get_data = get_json.get("data") or {}
        rec.note(
            "GET /api/v1/users/3（删除被拒后）",
            f"- 响应：HTTP {get_resp.status_code}\n```json\n{json.dumps(get_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "GET /users/3 仍 HTTP 200 / code=0 / data.id=3 / data.username='post-lab'",
            get_resp.status_code == 200
            and get_json.get("code") == 0
            and get_data.get("id") == 3
            and get_data.get("username") == "post-lab",
            f"status={get_resp.status_code} data={get_data}",
        )

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute("SELECT id, username, status, deleted_at FROM user WHERE id=3")
            post_lab_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM user")
            users_total_after = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM user WHERE deleted_at IS NULL")
            users_after = cur.fetchone()["c"]
            biz_after = {t: _table_stats(cur, t) for t in BIZ_TABLES}
            log_after = _table_stats(cur, "system_log")
            cur.execute(
                "SELECT COUNT(*) AS c FROM system_log WHERE action='user.delete' AND target_id='3' AND id > %s",
                (log_before["m"],),
            )
            new_delete_log = cur.fetchone()["c"]
        rec.note(
            "数据库计数前后对比",
            f"- post-lab 前后：`{post_lab_before}` -> `{post_lab_after}`\n"
            f"- user 总数/非删除：{users_total_before}/{users_before} -> {users_total_after}/{users_after}\n"
            f"- 业务表统计后：`{biz_after}`\n"
            f"- system_log 总数/最大 id：{log_before['c']}/{log_before['m']} -> {log_after['c']}/{log_after['m']}\n"
            f"- 新增 user.delete（target_id='3'）日志数：{new_delete_log}",
        )
        rec.check(
            "DB：post-lab 仍 deleted_at IS NULL、status=1",
            post_lab_after is not None
            and post_lab_after["deleted_at"] is None
            and post_lab_after["status"] == 1,
            f"post_lab_after={post_lab_after}",
        )
        rec.check(
            "DB：user 总数与非删除数不变",
            users_total_after == users_total_before and users_after == users_before,
            f"total={users_total_before}->{users_total_after} alive={users_before}->{users_after}",
        )
        rec.check(
            "DB：disposal_task/event_review/task_progress/disposal_feedback 总数与最大 id 不变",
            all(biz_after[t] == biz_before[t] for t in BIZ_TABLES),
            f"before={biz_before} after={biz_after}",
        )
        rec.check(
            "DB：system_log 总数与最大 id 不变（不写 user.delete 日志）",
            log_after["c"] == log_before["c"]
            and log_after["m"] == log_before["m"]
            and new_delete_log == 0,
            f"log={log_before}->{log_after} new_delete_log={new_delete_log}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-07-06(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
