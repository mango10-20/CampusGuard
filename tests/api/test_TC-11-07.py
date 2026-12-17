r"""TC-11-07 反馈内容为空（API）：post-lab 对 processing 任务 68 提交空/纯空白现场情况，
均 HTTP 400 / code=40001「参数校验失败：现场情况说明长度需为 1–2000 个字符」/ data=null；
任务与事件保持 processing，不写反馈、进度或日志。

断言来源：openspec/specs/task-dispatch/spec.md「提交处置反馈」「参数校验失败返回 40001」、
docs/course/测试用例表.md TC-11-07、tests/CASES.md TC-11-07。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-11-07.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-11-07_{RUN_TS}.md"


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
            f"# TC-11-07 执行报告（API） {RUN_TS}",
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


def _stats(cur):
    out = {}
    for t in ("disposal_feedback", "task_progress", "system_log", "event_review"):
        cur.execute(f"SELECT COUNT(*) AS c FROM {t}")
        c = cur.fetchone()["c"]
        cur.execute(f"SELECT COALESCE(MAX(id), 0) AS m FROM {t}")
        m = cur.fetchone()["m"]
        out[t] = (c, m)
    return out


def test_TC_11_07_empty_feedback_content():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-11-07.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        # 动态选取 processing 任务：承接岗位账号与事件摄像头同区域、事件 processing、尚无反馈。
        # 单独运行命中任务 68/事件 178/post-lab；run_all 顺序中 68 已被 TC-11-06 置为 pending_recheck，
        # 则命中前序遗留的 processing 任务（TC-11-09 同款动态选取策略）。
        with conn.cursor() as cur:
            cur.execute(
                "SELECT t.id AS task_id, t.task_no, t.status, t.submitted_at, t.assignee_id, "
                "t.handler_staff_id, t.event_id, e.status AS event_status, e.camera_id, "
                "cam.area_id AS camera_area_id, u.id AS user_id, u.username, "
                "st.id AS staff_id, st.name AS staff_name, st.area_id AS staff_area_id, st.enabled AS staff_enabled "
                "FROM disposal_task t JOIN event e ON e.id=t.event_id JOIN camera cam ON cam.id=e.camera_id "
                "JOIN user u ON u.id=t.assignee_id LEFT JOIN staff st ON st.id=t.handler_staff_id "
                "WHERE t.status='processing' AND e.status='processing' "
                "AND u.account_type='post' AND u.status=1 AND u.deleted_at IS NULL AND u.area_id=cam.area_id "
                "AND NOT EXISTS (SELECT 1 FROM disposal_feedback f WHERE f.task_id=t.id) "
                "ORDER BY t.id LIMIT 1"
            )
            task_before = cur.fetchone()
            if task_before is not None:
                cur.execute("SELECT id, status FROM event WHERE id=%s", (task_before["event_id"],))
                event_before = cur.fetchone()
            else:
                event_before = None
                cur.execute("SELECT id, status FROM event WHERE id=0")
                event_before = cur.fetchone()
            task_id = int(task_before["task_id"]) if task_before is not None else 0
            event_id = int(task_before["event_id"]) if task_before is not None else 0
            username = task_before["username"] if task_before is not None else "post-lab"
            area_id = int(task_before["camera_area_id"]) if task_before is not None else 0
            staff_id = None
            staff_name = None
            if task_before is not None:
                if task_before["staff_id"] is not None and int(task_before["staff_enabled"]) == 1 and int(task_before["staff_area_id"]) == area_id:
                    staff_id = int(task_before["staff_id"])
                    staff_name = task_before["staff_name"]
                else:
                    cur.execute(
                        "SELECT id, name FROM staff WHERE area_id=%s AND enabled=1 ORDER BY id LIMIT 1",
                        (area_id,),
                    )
                    st_row = cur.fetchone()
                    if st_row is not None:
                        staff_id = int(st_row["id"])
                        staff_name = st_row["name"]
            cur.execute("SELECT COUNT(*) AS c FROM disposal_feedback WHERE task_id=%s", (task_id,))
            fb68_before = cur.fetchone()["c"]
            stats_before = _stats(cur)

        rec.note(
            "前置：动态选取 processing 任务",
            f"- 任务：`{json.dumps(task_before, ensure_ascii=False, default=str)}`\n"
            f"- 事件：`{json.dumps(event_before, ensure_ascii=False, default=str)}`\n"
            f"- 表计数/最大 id：{stats_before}",
        )
        login = client.post("/auth/login", json={"username": username, "password": "Post@123"})
        login_json = login.json() if login.content else {}
        token = (login_json.get("data") or {}).get("token") or ""
        headers = {"Authorization": f"Bearer {token}"}
        rec.note(
            f"前置：{username} 登录与基线",
            f"- 登录 HTTP {login.status_code} / code={login_json.get('code')} / token 非空={bool(token)}\n"
            f"- 任务 {task_id}：{task_before}；事件 {event_id}：{event_before}；任务 {task_id} 反馈数：{fb68_before}",
        )
        ok_pre = rec.check(
            f"前置：{username} 登录成功，任务 {task_id} processing（assignee_id={task_before['assignee_id'] if task_before else None}）且无反馈，事件 {event_id} processing",
            login.status_code == 200 and login_json.get("code") == 0 and bool(token)
            and task_before is not None
            and task_before["status"] == "processing"
            and task_before["submitted_at"] is None and fb68_before == 0
            and event_before["status"] == "processing"
            and staff_id is not None,
            f"login={login.status_code} task={task_before} event={event_before} fb={fb68_before}",
        )
        if not ok_pre:
            return

        # 详情基线
        rd0 = client.get(f"/tasks/{task_id}", headers=headers)
        jd0 = rd0.json() if rd0.content else {}
        d0 = jd0.get("data") or {}
        progress0 = d0.get("progress") or []
        feedbacks0 = d0.get("feedbacks") or []

        expected_keyword = "现场情况说明长度需为 1–2000 个字符"
        cases = [
            ("①", {"staffId": staff_id, "content": "", "result": "已现场处置"}),
            ("②", {"staffId": staff_id, "content": "   ", "result": "已现场处置"}),
        ]
        results = []
        for tag, body in cases:
            r = client.post(f"/tasks/{task_id}/feedback", json=body, headers=headers)
            j = r.json() if r.content else {}
            results.append((tag, body, r.status_code, j))
        rec.note(
            "空/纯空白现场情况提交反馈",
            "\n".join(f"- {tag} body={body}：HTTP {code} / code={j.get('code')} / message={j.get('message')} / data={j.get('data')}"
                      for tag, body, code, j in results),
        )
        for tag, body, code, j in results:
            msg = j.get("message") or ""
            rec.check(
                f"{tag} content={body['content']!r}：HTTP 400 / code=40001 / message 以「参数校验失败：」开头且含「{expected_keyword}」/ data=null",
                code == 400
                and j.get("code") == 40001
                and msg.startswith("参数校验失败：")
                and expected_keyword in msg
                and j.get("data") is None,
                f"status={code} body={str(j)[:300]}",
            )

        rd = client.get(f"/tasks/{task_id}", headers=headers)
        jd = rd.json() if rd.content else {}
        d = jd.get("data") or {}
        progress = d.get("progress") or []
        feedbacks = d.get("feedbacks") or []
        rec.note(
            f"③ GET /tasks/{task_id}（{username}）",
            f"- HTTP {rd.status_code} / code={jd.get('code')}\n"
            f"- status={d.get('status')} / eventStatus={(d.get('event') or {}).get('eventStatus')} / feedbacks={len(feedbacks)} / progress={len(progress)}（基线 {len(progress0)}/{len(feedbacks0)}）",
        )
        rec.check(
            f"③ 任务 {task_id} 详情仍 processing / 事件 processing / feedbacks 为空 / progress 条数不变",
            rd.status_code == 200
            and jd.get("code") == 0
            and d.get("status") == "processing"
            and (d.get("event") or {}).get("eventStatus") == "processing"
            and feedbacks == []
            and len(feedbacks0) == 0
            and len(progress) == len(progress0),
            f"status={rd.status_code} body={rd.text[:400]}",
        )

        with conn.cursor() as cur:
            cur.execute("SELECT id, status, submitted_at FROM disposal_task WHERE id=%s", (task_id,))
            task_after = cur.fetchone()
            cur.execute("SELECT id, status FROM event WHERE id=%s", (event_id,))
            event_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM disposal_feedback WHERE task_id=%s", (task_id,))
            fb68_after = cur.fetchone()["c"]
            stats_after = _stats(cur)
        rec.note(
            "数据库：失败请求前后",
            f"- 任务 {task_id}：{task_after}；事件 {event_id}：{event_after}；任务 {task_id} 反馈数：{fb68_after}\n"
            f"- 表计数/最大 id：{stats_before} -> {stats_after}",
        )
        rec.check(
            f"DB：任务 {task_id} 仍 processing 且 submitted_at NULL，事件 {event_id} 仍 processing，任务 {task_id} 反馈数 0",
            task_after["status"] == "processing"
            and task_after["submitted_at"] is None
            and event_after["status"] == "processing"
            and fb68_after == 0,
            f"task={task_after} event={event_after} fb={fb68_after}",
        )
        rec.check(
            "DB：disposal_feedback/task_progress/system_log/event_review 计数与最大 id 不变",
            stats_after == stats_before,
            f"before={stats_before} after={stats_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-11-07(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
