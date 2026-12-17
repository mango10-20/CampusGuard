r"""TC-06-02 guard 越权指派（API 部分）：无 task:dispatch 的岗位账号 post-lab /
post-gate / post-dorm 调 POST /api/v1/tasks 返回 40301，不带 token 返回 40101，
失败请求不改变事件 176 状态、不新增任务/进度/日志/复核记录。

断言来源：openspec/specs/task-dispatch/spec.md「人工指派任务」及「无权限与未登录」
Scenario（岗位账号 post-gate 无 task:dispatch 调 POST /tasks → 403/40301；未登录 →
401/40101）、docs/04-接口契约.md、docs/course/测试用例表.md TC-06-02、
tests/CASES.md TC-06-02。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-06-02.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-06-02_{RUN_TS}.md"

EVENT_ID = 176
GUARD_PERMS = {
    "camera:view",
    "event:view",
    "event:review",
    "task:view",
    "task:handle",
    "stat:view",
}
GUARD_ACCOUNTS = [
    (3, "post-lab", 2),
    (7, "post-gate", 6),
    (4, "post-dorm", 3),
]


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
            f"# TC-06-02 执行报告（API） {RUN_TS}",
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
    resp = client.post("/auth/login", json={"username": username, "password": password})
    body = resp.json() if resp.content else {}
    data = body.get("data") if isinstance(body.get("data"), dict) else {}
    return resp, body, data


def _post_task(client, body, token=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    resp = client.post("/tasks", json=body, headers=headers)
    payload = resp.json() if resp.content else {}
    return resp, payload


def _db_snapshot(conn):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT status FROM event WHERE id = %s",
            (EVENT_ID,),
        )
        row = cur.fetchone()
        event_status = row["status"] if row else None
        cur.execute("SELECT COUNT(*) AS c FROM disposal_task")
        task_count = int(cur.fetchone()["c"])
        cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM disposal_task")
        task_max = int(cur.fetchone()["m"])
        cur.execute("SELECT COUNT(*) AS c FROM disposal_task WHERE event_id = %s", (EVENT_ID,))
        event_task_count = int(cur.fetchone()["c"])
        cur.execute("SELECT COUNT(*) AS c FROM task_progress")
        progress_count = int(cur.fetchone()["c"])
        cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM task_progress")
        progress_max = int(cur.fetchone()["m"])
        cur.execute("SELECT COUNT(*) AS c FROM system_log")
        log_count = int(cur.fetchone()["c"])
        cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
        log_max = int(cur.fetchone()["m"])
        cur.execute("SELECT COUNT(*) AS c FROM event_review")
        review_count = int(cur.fetchone()["c"])
    return {
        "event_status": event_status,
        "task_count": task_count,
        "task_max": task_max,
        "event_task_count": event_task_count,
        "progress_count": progress_count,
        "progress_max": progress_max,
        "log_count": log_count,
        "log_max": log_max,
        "review_count": review_count,
    }


def test_TC_06_02_guard_cannot_assign():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-06-02.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, username, real_name, account_type, area_id, status, deleted_at "
                "FROM user WHERE username IN ('post-lab', 'post-gate', 'post-dorm', 'admin') ORDER BY id"
            )
            users = {r["username"]: r for r in cur.fetchall()}
            cur.execute(
                "SELECT r.code, r.permissions FROM user_role ur JOIN role r ON r.id = ur.role_id "
                "WHERE r.code = 'guard' LIMIT 1"
            )
            guard_role = cur.fetchone()
            guard_role_perms = set()
            if guard_role is not None:
                perms = guard_role["permissions"]
                if isinstance(perms, (bytes, bytearray)):
                    perms = perms.decode("utf-8", errors="replace")
                if isinstance(perms, str):
                    perms = json.loads(perms)
                guard_role_perms = set(perms or [])
            cur.execute(
                "SELECT r.permissions FROM user_role ur JOIN role r ON r.id = ur.role_id WHERE ur.user_id = 1"
            )
            admin_perms = set()
            for row in cur.fetchall():
                perms = row["permissions"]
                if isinstance(perms, (bytes, bytearray)):
                    perms = perms.decode("utf-8", errors="replace")
                if isinstance(perms, str):
                    perms = json.loads(perms)
                admin_perms |= set(perms or [])
        snap_before_login = _db_snapshot(conn)
        rec.note(
            "前置：事件 176、guard 账号与权限基线",
            f"- 数据库快照（请求前）：`{json.dumps(snap_before_login, ensure_ascii=False)}`\n"
            f"- role(guard) 权限点：`{sorted(guard_role_perms)}`\n"
            f"- admin 权限点含 task:dispatch：`{'task:dispatch' in admin_perms}`\n"
            f"- user(post-lab)：`{json.dumps(users.get('post-lab'), ensure_ascii=False, default=str)}`\n"
            f"- user(post-gate)：`{json.dumps(users.get('post-gate'), ensure_ascii=False, default=str)}`\n"
            f"- user(post-dorm)：`{json.dumps(users.get('post-dorm'), ensure_ascii=False, default=str)}`",
        )
        rec.check(
            "前置：事件 176 存在且状态为 pending_dispatch（单独基线）或 pending_accept（run_all 顺序中 TC-06-01 之后）",
            snap_before_login["event_status"] in ("pending_dispatch", "pending_accept"),
            f"snap={snap_before_login}",
        )
        rec.check(
            "前置：guard 角色权限点为 6 项且不含 task:dispatch；admin 具备 task:dispatch",
            guard_role_perms == GUARD_PERMS and "task:dispatch" not in guard_role_perms,
            f"guard_perms={sorted(guard_role_perms)}",
        )
        rec.check(
            "前置：post-lab(id=3, area 2)、post-gate(id=7, area 6)、post-dorm(id=4, area 3) 均为 post 账号且启用未删除",
            all(
                users.get(name, {}).get("id") == uid
                and users.get(name, {}).get("account_type") == "post"
                and users.get(name, {}).get("area_id") == area
                and users.get(name, {}).get("status") == 1
                and users.get(name, {}).get("deleted_at") is None
                for uid, name, area in GUARD_ACCOUNTS
            )
            and "task:dispatch" in admin_perms,
            f"users={users} admin_perms={sorted(admin_perms)}",
        )

        # ---- ① 三个 guard 账号登录 ----
        tokens = {}
        for uid, username, area in GUARD_ACCOUNTS:
            resp, body, data = _login(client, username, "Post@123")
            token = data.get("token")
            user_data = data.get("user") if isinstance(data.get("user"), dict) else {}
            perms = set(user_data.get("permissions") or [])
            tokens[username] = token
            rec.note(
                f"① {username} 登录",
                f"- 响应：HTTP {resp.status_code} code={body.get('code')} "
                f"user.id={user_data.get('id')} accountType={user_data.get('accountType')} "
                f"areaId={user_data.get('areaId')} roles={user_data.get('roles')}\n"
                f"- permissions：`{sorted(perms)}`",
            )
            rec.check(
                f"① {username} 登录 HTTP 200 / code == 0 / token 非空 / user.id == {uid} / accountType == post / areaId == {area}",
                resp.status_code == 200
                and body.get("code") == 0
                and isinstance(token, str)
                and len(token) > 0
                and user_data.get("id") == uid
                and user_data.get("accountType") == "post"
                and user_data.get("areaId") == area,
                f"status={resp.status_code} body={resp.text[:400]}",
            )
            rec.check(
                f"① {username} user.permissions == guard 角色 6 项且不含 task:dispatch",
                perms == GUARD_PERMS and "task:dispatch" not in perms,
                f"perms={sorted(perms)}",
            )

        snap_before_requests = _db_snapshot(conn)
        rec.check(
            "登录不改变事件 176 状态与任务/进度/日志/复核计数（作为请求前基准）",
            snap_before_requests == snap_before_login,
            f"before_login={snap_before_login} before_requests={snap_before_requests}",
        )

        # ---- ②③④ guard 越权指派 ----
        cases = [
            ("post-lab", {"eventId": EVENT_ID, "assigneeId": 7}),
            ("post-lab", {"eventId": EVENT_ID, "assigneeId": 3}),
            ("post-gate", {"eventId": EVENT_ID, "assigneeId": 7}),
            ("post-dorm", {"eventId": EVENT_ID, "assigneeId": 7}),
        ]
        for idx, (username, req_body) in enumerate(cases, 1):
            resp, body = _post_task(client, req_body, token=tokens[username])
            rec.note(
                f"越权请求 #{idx}：{username} POST /tasks",
                f"- 请求：`POST {BASE}/tasks` body=`{json.dumps(req_body, ensure_ascii=False)}`\n"
                f"- 响应：HTTP {resp.status_code} body=`{resp.text[:500]}`",
            )
            rec.check(
                f"{username} 指派 {req_body} 返回 HTTP 403 / code == 40301 / message == 无该操作权限 / data == null",
                resp.status_code == 403
                and body.get("code") == 40301
                and body.get("message") == "无该操作权限"
                and body.get("data") is None,
                f"status={resp.status_code} body={resp.text[:400]}",
            )

        # ---- ⑤ 未登录与非法 token ----
        resp_none, body_none = _post_task(client, {"eventId": EVENT_ID, "assigneeId": 7}, token=None)
        rec.note(
            "⑤ 不带 token POST /tasks",
            f"- 响应：HTTP {resp_none.status_code} body=`{resp_none.text[:500]}`",
        )
        rec.check(
            "⑤ 不带 Authorization 头提交指派：HTTP 401 / code == 40101 / message == 未登录或登录已失效 / data == null",
            resp_none.status_code == 401
            and body_none.get("code") == 40101
            and body_none.get("message") == "未登录或登录已失效"
            and body_none.get("data") is None,
            f"status={resp_none.status_code} body={resp_none.text[:400]}",
        )
        resp_bad = client.post(
            "/tasks",
            json={"eventId": EVENT_ID, "assigneeId": 7},
            headers={"Authorization": "Bearer invalid.token.value"},
        )
        body_bad = resp_bad.json() if resp_bad.content else {}
        rec.note(
            "⑤ 非法 token POST /tasks",
            f"- 响应：HTTP {resp_bad.status_code} body=`{resp_bad.text[:500]}`",
        )
        rec.check(
            "⑤ 非法 token 提交指派：HTTP 401 / code == 40101 / message == 未登录或登录已失效 / data == null",
            resp_bad.status_code == 401
            and body_bad.get("code") == 40101
            and body_bad.get("message") == "未登录或登录已失效"
            and body_bad.get("data") is None,
            f"status={resp_bad.status_code} body={resp_bad.text[:400]}",
        )

        # ---- 数据库断言 ----
        snap_after = _db_snapshot(conn)
        rec.note(
            "数据库：失败请求后的快照",
            f"- 请求前：`{json.dumps(snap_before_requests, ensure_ascii=False)}`\n"
            f"- 请求后：`{json.dumps(snap_after, ensure_ascii=False)}`",
        )
        rec.check(
            "DB：事件 176 status 与执行前一致",
            snap_after["event_status"] == snap_before_requests["event_status"],
            f"before={snap_before_requests['event_status']} after={snap_after['event_status']}",
        )
        rec.check(
            "DB：disposal_task 总数与最大 id 不变，事件 176 任务行数不变",
            snap_after["task_count"] == snap_before_requests["task_count"]
            and snap_after["task_max"] == snap_before_requests["task_max"]
            and snap_after["event_task_count"] == snap_before_requests["event_task_count"],
            f"before={snap_before_requests} after={snap_after}",
        )
        rec.check(
            "DB：task_progress 总数与最大 id 不变",
            snap_after["progress_count"] == snap_before_requests["progress_count"]
            and snap_after["progress_max"] == snap_before_requests["progress_max"],
            f"before={snap_before_requests} after={snap_after}",
        )
        rec.check(
            "DB：system_log 总数与最大 id 不变",
            snap_after["log_count"] == snap_before_requests["log_count"]
            and snap_after["log_max"] == snap_before_requests["log_max"],
            f"before={snap_before_requests} after={snap_after}",
        )
        rec.check(
            "DB：event_review 总数不变",
            snap_after["review_count"] == snap_before_requests["review_count"],
            f"before={snap_before_requests['review_count']} after={snap_after['review_count']}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        client.close()
        if conn is not None:
            conn.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)
        print(f"REPORT={REPORT_PATH}")
        print(f"RESULT {rec.passed} PASS / {rec.failed} FAIL")
    assert rec.failed == 0, f"{rec.failed} assertion(s) failed"
