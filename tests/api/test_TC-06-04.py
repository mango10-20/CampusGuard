r"""TC-06-04 承接账号无处理权限（API）：创建临时 viewer 账号（权限仅 event:view/stat:view，无 task:handle），
admin 对待派发事件 176 指派给该账号或不存在账号，均 HTTP 400 / code=40001
「参数校验失败：承接账号不可用或无权处理任务」/ data=null；事件仍 pending_dispatch，不生成任务/进度/日志。

断言来源：openspec/specs/task-dispatch/spec.md「人工指派 / 承接账号不符合条件返回 40001」、
docs/course/测试用例表.md TC-06-04、tests/CASES.md TC-06-04。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-06-04.py -q
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx
import pymysql

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://127.0.0.1:8000/api/v1"
REPORT_DIR = ROOT / "tests" / "reports"
RUN_TS = datetime.now().strftime("%Y%m%d_%H%M%S")
REPORT_PATH = REPORT_DIR / f"run_TC-06-04_{RUN_TS}.md"
TEMP_USERNAME = f"tc0604_viewer_{RUN_TS}"
EXPECTED_MSG = "参数校验失败：承接账号不可用或无权处理任务"
EVENT_ID = 176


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
            f"# TC-06-04 执行报告（API） {RUN_TS}",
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


def _count_max(cur, table):
    cur.execute(f"SELECT COUNT(*) AS c FROM {table}")
    c = cur.fetchone()["c"]
    cur.execute(f"SELECT COALESCE(MAX(id),0) AS m FROM {table}")
    m = cur.fetchone()["m"]
    return c, m


def test_TC_06_04_assignee_without_task_handle():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-06-04.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    temp_id = None
    log_base = None
    event_id = EVENT_ID
    temp_event_restore = None
    picked_mode = "existing"
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM user WHERE deleted_at IS NULL")
            users_base = cur.fetchone()["c"]
            # 选取可派发事件：优先 baseline/前序遗留的 pending_dispatch 且无未完成任务的事件；
            # run_all 顺序中若 TC-06-01 已把 176 派发（pending_accept 且有未完成任务），
            # 则临时取一件 pending 且无未完成任务的事件置为 pending_dispatch，收尾恢复。
            cur.execute(
                "SELECT e.id, e.status FROM event e "
                "WHERE e.status='pending_dispatch' AND NOT EXISTS ("
                "SELECT 1 FROM disposal_task t WHERE t.event_id=e.id "
                "AND t.status IN ('pending_accept','processing','pending_recheck')) "
                "ORDER BY e.id LIMIT 1"
            )
            cand = cur.fetchone()
            if cand is None:
                cur.execute(
                    "SELECT e.id, e.status FROM event e "
                    "WHERE e.status='pending' AND NOT EXISTS ("
                    "SELECT 1 FROM disposal_task t WHERE t.event_id=e.id "
                    "AND t.status IN ('pending_accept','processing','pending_recheck')) "
                    "ORDER BY e.id LIMIT 1"
                )
                cand = cur.fetchone()
                if cand is not None:
                    event_id = int(cand["id"])
                    temp_event_restore = {"id": event_id, "status": cand["status"]}
                    cur.execute("UPDATE event SET status='pending_dispatch' WHERE id=%s", (event_id,))
                    picked_mode = "temporary_sql"
            else:
                event_id = int(cand["id"])
            cur.execute("SELECT status FROM event WHERE id=%s", (event_id,))
            event_before = cur.fetchone()
            cur.execute(
                "SELECT COUNT(*) AS c FROM disposal_task WHERE event_id=%s AND status IN ('pending_accept','processing','pending_recheck')",
                (event_id,),
            )
            unfinished_base = cur.fetchone()["c"]
            log_base = _count_max(cur, "system_log")

        login = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        login_json = login.json() if login.content else {}
        admin_token = (login_json.get("data") or {}).get("token") or ""
        headers = {"Authorization": f"Bearer {admin_token}"}
        rec.note(
            "前置：基线",
            f"- admin 登录 HTTP {login.status_code} / code={login_json.get('code')} / token 非空={bool(admin_token)}\n"
            f"- 非删除账号数：{users_base}；事件 {event_id}（选取方式：{picked_mode}）：{event_before}；未完成任务数：{unfinished_base}；system_log 基线：{log_base}",
        )
        rec.check(
            f"前置：admin 登录成功，非删除账号 8 个，事件 {event_id} pending_dispatch 且无未完成任务",
            login.status_code == 200 and login_json.get("code") == 0 and bool(admin_token)
            and users_base == 8 and event_before is not None and event_before["status"] == "pending_dispatch"
            and unfinished_base == 0,
            f"login={login.status_code} users={users_base} event={event_before} unfinished={unfinished_base}",
        )

        # 创建临时 viewer 账号
        create_body = {
            "username": TEMP_USERNAME,
            "realName": "无处理权限测试账号",
            "accountType": "personal",
            "staffId": 2,
            "roleIds": [3],
            "password": "Viewer@1234",
        }
        create = client.post("/users", json=create_body, headers=headers)
        create_json = create.json() if create.content else {}
        temp_id = (create_json.get("data") or {}).get("id")
        rec.note(
            "创建临时 viewer 账号",
            f"- 响应：HTTP {create.status_code} / code={create_json.get('code')} / data={create_json.get('data')}",
        )
        rec.check(
            "前置：创建临时 viewer 账号成功（HTTP 200 / code=0 / id 为正整数）",
            create.status_code == 200 and create_json.get("code") == 0 and isinstance(temp_id, int),
            f"status={create.status_code} body={create.text[:300]}",
        )

        # viewer 登录确认无 task:handle
        viewer_login = client.post("/auth/login", json={"username": TEMP_USERNAME, "password": "Viewer@1234"})
        viewer_json = viewer_login.json() if viewer_login.content else {}
        viewer_data = viewer_json.get("data") or {}
        viewer_user = viewer_data.get("user") or {}
        perms = viewer_user.get("permissions") or []
        rec.note(
            "临时 viewer 账号登录",
            f"- HTTP {viewer_login.status_code} / code={viewer_json.get('code')} / roles={viewer_user.get('roles')} / permissions={perms}",
        )
        rec.check(
            "临时账号登录成功且 permissions 不含 task:handle",
            viewer_login.status_code == 200
            and viewer_json.get("code") == 0
            and bool(viewer_data.get("token"))
            and "task:handle" not in perms
            and sorted(perms) == ["event:view", "stat:view"],
            f"status={viewer_login.status_code} body={viewer_login.text[:300]}",
        )

        # 失败请求前快照（含创建后的日志）
        with conn.cursor() as cur:
            task_snap = _count_max(cur, "disposal_task")
            prog_snap = _count_max(cur, "task_progress")
            log_snap = _count_max(cur, "system_log")
            rev_snap = _count_max(cur, "event_review")

        # ② 指派给无 task:handle 账号
        r1 = client.post("/tasks", json={"eventId": event_id, "assigneeId": temp_id}, headers=headers)
        j1 = r1.json() if r1.content else {}
        rec.note(
            "② POST /tasks assigneeId=临时 viewer",
            f"- HTTP {r1.status_code} / code={j1.get('code')} / message={j1.get('message')} / data={j1.get('data')}",
        )
        rec.check(
            f"② 指派给无 task:handle 账号：HTTP 400 / code=40001 / message「{EXPECTED_MSG}」/ data=null",
            r1.status_code == 400 and j1.get("code") == 40001 and j1.get("message") == EXPECTED_MSG and j1.get("data") is None,
            f"status={r1.status_code} body={r1.text[:300]}",
        )

        # ③ 指派给不存在账号
        r2 = client.post("/tasks", json={"eventId": event_id, "assigneeId": 999999}, headers=headers)
        j2 = r2.json() if r2.content else {}
        rec.note(
            "③ POST /tasks assigneeId=999999",
            f"- HTTP {r2.status_code} / code={j2.get('code')} / message={j2.get('message')} / data={j2.get('data')}",
        )
        rec.check(
            f"③ 指派给不存在账号：HTTP 400 / code=40001 / message「{EXPECTED_MSG}」/ data=null",
            r2.status_code == 400 and j2.get("code") == 40001 and j2.get("message") == EXPECTED_MSG and j2.get("data") is None,
            f"status={r2.status_code} body={r2.text[:300]}",
        )

        # ④ 事件仍待派发
        r3 = client.get(f"/events/{event_id}", headers=headers)
        j3 = r3.json() if r3.content else {}
        d3 = j3.get("data") or {}
        rec.note(
            f"④ GET /events/{event_id}",
            f"- HTTP {r3.status_code} / code={j3.get('code')} / status={d3.get('status')} / statusLabel={d3.get('statusLabel')}",
        )
        rec.check(
            f"④ 事件 {event_id} 仍 pending_dispatch / statusLabel=待派发",
            r3.status_code == 200 and j3.get("code") == 0 and d3.get("status") == "pending_dispatch" and d3.get("statusLabel") == "待派发",
            f"status={r3.status_code} body={r3.text[:300]}",
        )

        # ---- DB 断言 ----
        with conn.cursor() as cur:
            cur.execute("SELECT status FROM event WHERE id=%s", (event_id,))
            event_after = cur.fetchone()
            task_after = _count_max(cur, "disposal_task")
            prog_after = _count_max(cur, "task_progress")
            log_after = _count_max(cur, "system_log")
            rev_after = _count_max(cur, "event_review")
            cur.execute(
                "SELECT COUNT(*) AS c FROM disposal_task WHERE event_id=%s AND status IN ('pending_accept','processing','pending_recheck')",
                (event_id,),
            )
            unfinished_after = cur.fetchone()["c"]
        rec.note(
            "数据库：失败指派前后",
            f"- 事件 {event_id}：{event_after}；未完成任务数：{unfinished_base} -> {unfinished_after}\n"
            f"- disposal_task {task_snap} -> {task_after}；task_progress {prog_snap} -> {prog_after}；"
            f"system_log {log_snap} -> {log_after}；event_review {rev_snap} -> {rev_after}",
        )
        rec.check(
            f"DB：事件 {event_id} 仍 pending_dispatch 且无未完成任务；disposal_task/task_progress/event_review 计数与最大 id 不变",
            event_after["status"] == "pending_dispatch"
            and unfinished_after == 0
            and task_after == task_snap
            and prog_after == prog_snap
            and rev_after == rev_snap,
            f"event={event_after} unfinished={unfinished_after} task={task_snap}->{task_after} prog={prog_snap}->{prog_after} rev={rev_snap}->{rev_after}",
        )
        rec.check(
            "DB：失败指派不写日志（system_log 计数与最大 id 相对创建后快照不变）",
            log_after == log_snap,
            f"log {log_snap} -> {log_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            try:
                if temp_event_restore is not None:
                    with conn.cursor() as cur:
                        cur.execute(
                            "UPDATE event SET status=%s WHERE id=%s",
                            (temp_event_restore["status"], temp_event_restore["id"]),
                        )
                        cur.execute("SELECT status FROM event WHERE id=%s", (temp_event_restore["id"],))
                        ev_restored = cur.fetchone()
                    rec.check(
                        f"收尾：临时置为 pending_dispatch 的事件 {temp_event_restore['id']} 已恢复为 {temp_event_restore['status']}",
                        ev_restored is not None and ev_restored["status"] == temp_event_restore["status"],
                        f"restored={ev_restored}",
                    )
                if True:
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
                        cur.execute("SELECT COUNT(*) AS c FROM user WHERE deleted_at IS NULL")
                        users_cleanup = cur.fetchone()["c"]
                        log_cleanup = _count_max(cur, "system_log")
                    rec.check(
                        "收尾：清理临时 viewer 账号后非删除账号数恢复 8、system_log 计数与最大 id 恢复执行前",
                        log_base is not None and users_cleanup == 8 and log_cleanup == log_base,
                        f"users={users_cleanup} log={log_cleanup}/{log_base}",
                    )
            except Exception:
                pass
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-06-04(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
