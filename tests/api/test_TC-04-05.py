"""TC-04-05 岗位账号缺 staffId：返回 40001 且不落库。

断言来源：openspec/specs/event-review/spec.md「复核请求校验与选人约束 / 岗位账号未提交 staffId」、
docs/04 §5 复核端点、docs/05 §1.7、docs/course/测试用例表.md TC-04-05。

运行：
    D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-04-05.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-04-05_{RUN_TS}.md"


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
            f"# TC-04-05 执行报告 {RUN_TS}",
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


def _get(d, *keys, default=None):
    cur = d
    for k in keys:
        if not isinstance(cur, dict) or k not in cur:
            return default
        cur = cur[k]
    return cur


def test_TC_04_05_post_account_missing_staff_id():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-04-05.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
        # ---- 登录 post-lab ----
        login_body = {"username": "post-lab", "password": "Post@123"}
        login_resp = client.post("/auth/login", json=login_body)
        login_json = login_resp.json() if login_resp.content else {}
        token = _get(login_json, "data", "token")
        login_user = _get(login_json, "data", "user", default={}) or {}
        rec.note(
            "登录 post-lab",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(login_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {login_resp.status_code} code={login_json.get('code')} token={'有' if token else '无'} "
            f"user=`{json.dumps(login_user, ensure_ascii=False)}`",
        )
        if not rec.check("post-lab 登录 HTTP 200 且 code=0 且有 token",
                         login_resp.status_code == 200 and login_json.get("code") == 0 and bool(token),
                         f"status={login_resp.status_code} body={login_resp.text[:500]}"):
            return
        if not rec.check("登录账号为岗位账号 post-lab（account_type=post, areaId=2）",
                         login_user.get("accountType") == "post" and login_user.get("areaId") == 2,
                         f"user={login_user}"):
            return
        headers = {"Authorization": f"Bearer {token}"}

        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)

        # ---- 取区域 2 的 pending 事件 ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT e.id, e.event_no, e.event_type, e.event_level, e.status, "
                "c.id AS camera_id, c.code AS camera_code, c.area_id "
                "FROM event e JOIN camera c ON c.id = e.camera_id "
                "WHERE e.status='pending' AND c.area_id=2 ORDER BY e.id LIMIT 1"
            )
            target = cur.fetchone()
            cur.execute(
                "SELECT id, staff_id, real_name FROM user WHERE username='admin' AND account_type='personal'"
            )
            admin_row = cur.fetchone()

        rec.note(
            "目标事件",
            f"- 查询：Camera.area_id=2（实验楼）status=pending 按 id 取第一条\n"
            f"- 结果：`{json.dumps(target, ensure_ascii=False, default=str)}`",
        )
        if not rec.check("前置：区域 2 存在 pending 事件",
                         target is not None and target["area_id"] == 2 and target["status"] == "pending",
                         f"target={target}"):
            return
        event_id = target["id"]

        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM event_review WHERE event_id=%s", (event_id,))
            review_before = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task WHERE event_id=%s", (event_id,))
            task_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM disposal_task")
            max_task_id = cur.fetchone()["m"]
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM task_progress")
            max_progress_id = cur.fetchone()["m"]
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM event_review")
            max_review_id = cur.fetchone()["m"]

        rec.note(
            "前置计数",
            f"- 事件 {event_id}：event_review={review_before} disposal_task={task_before}\n"
            f"- 全局 max id：task={max_task_id} progress={max_progress_id} review={max_review_id}",
        )

        # ---- 提交复核 valid（不带 staffId）----
        review_req_body = {"result": "valid"}
        review_url = f"{BASE}/events/{event_id}/review"
        resp = client.post(f"/events/{event_id}/review", json=review_req_body, headers=headers)
        resp_json = resp.json() if resp.content else {}
        rec.note(
            "复核请求与响应",
            f"- 请求：`POST {review_url}` headers=`Authorization: Bearer <post-lab token>` "
            f"body=`{json.dumps(review_req_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp.status_code}\n```json\n{json.dumps(resp_json, ensure_ascii=False, indent=2)}\n```",
        )

        # ---- HTTP 断言 ----
        rec.check("HTTP 400", resp.status_code == 400,
                  f"status={resp.status_code} body={resp.text[:800]}")
        rec.check("code == 40001", resp_json.get("code") == 40001,
                  f"code={resp_json.get('code')} message={resp_json.get('message')}")
        rec.check("data == null", "data" in resp_json and resp_json.get("data") is None,
                  f"data={resp_json.get('data')!r}")

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute("SELECT status FROM event WHERE id=%s", (event_id,))
            ev_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM event_review WHERE event_id=%s", (event_id,))
            review_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM event_review")
            new_max_review_id = cur.fetchone()["m"]
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task WHERE event_id=%s", (event_id,))
            task_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM disposal_task")
            new_max_task_id = cur.fetchone()["m"]
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM task_progress")
            new_max_progress_id = cur.fetchone()["m"]

        rec.note(
            "数据库落库结果",
            f"- event.status：`{json.dumps(ev_after, ensure_ascii=False, default=str)}`\n"
            f"- event_review（事件 {event_id}）：before={review_before} after={review_after}；"
            f"global max before={max_review_id} after={new_max_review_id}\n"
            f"- disposal_task（事件 {event_id}）：before={task_before} after={task_after}；"
            f"global max before={max_task_id} after={new_max_task_id}\n"
            f"- task_progress max：before={max_progress_id} after={new_max_progress_id}",
        )

        rec.check("事件仍为 pending",
                  ev_after is not None and ev_after["status"] == "pending", f"ev_after={ev_after}")
        rec.check("未新增 event_review（事件行数与全局最大 id 不变）",
                  review_after == review_before and new_max_review_id == max_review_id,
                  f"before={review_before} after={review_after} "
                  f"max_before={max_review_id} max_after={new_max_review_id}")
        rec.check("未新增 disposal_task（事件行数与全局最大 id 不变）",
                  task_after == task_before and new_max_task_id == max_task_id,
                  f"before={task_before} after={task_after} "
                  f"max_before={max_task_id} max_after={new_max_task_id}")
        rec.check("未新增 task_progress（全局最大 id 不变）",
                  new_max_progress_id == max_progress_id,
                  f"max_before={max_progress_id} max_after={new_max_progress_id}")

        # ---- 详情接口复核 ----
        detail_resp = client.get(f"/events/{event_id}", headers=headers)
        detail_json = detail_resp.json() if detail_resp.content else {}
        rec.check("GET /events/{id} 返回 status == pending",
                  detail_resp.status_code == 200 and _get(detail_json, "data", "status") == "pending",
                  f"HTTP {detail_resp.status_code} data.status={_get(detail_json, 'data', 'status')} "
                  f"body={detail_resp.text[:500]}")
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-04-05 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
