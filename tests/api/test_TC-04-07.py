r"""TC-04-07 重复复核：对已复核终态事件再提交 valid，返回 409/40901 且不落库。

断言来源：openspec/specs/event-review/spec.md「复核无效与重复复核冲突 / 已被复核的事件再次复核」、
docs/04 §5 复核端点、docs/05 §1.2 表外转移 / §1.4 并发处理、docs/course/测试用例表.md TC-04-07。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-04-07.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-04-07_{RUN_TS}.md"

FALSE_ALARM_EVENT_ID = 182
ARCHIVED_EVENT_ID = 181
MSG_KEYWORD = "该事件已被他人复核"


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
            f"# TC-04-07 执行报告 {RUN_TS}",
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


def test_TC_04_07_duplicate_review_conflict():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-04-07.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
        # ---- 登录 admin ----
        login_body = {"username": "admin", "password": "Admin@123"}
        login_resp = client.post("/auth/login", json=login_body)
        login_json = login_resp.json() if login_resp.content else {}
        token = _get(login_json, "data", "token")
        login_user = _get(login_json, "data", "user", default={}) or {}
        rec.note(
            "登录 admin",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(login_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {login_resp.status_code} code={login_json.get('code')} token={'有' if token else '无'} "
            f"user=`{json.dumps(login_user, ensure_ascii=False)}`",
        )
        if not rec.check("admin 登录 HTTP 200 且 code=0 且有 token",
                         login_resp.status_code == 200 and login_json.get("code") == 0 and bool(token),
                         f"status={login_resp.status_code} body={login_resp.text[:500]}"):
            return
        headers = {"Authorization": f"Bearer {token}"}

        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)

        # ---- 前置：目标终态事件 ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, event_no, event_type, status FROM event WHERE id IN (%s, %s) ORDER BY id",
                (FALSE_ALARM_EVENT_ID, ARCHIVED_EVENT_ID),
            )
            events = {row["id"]: row for row in cur.fetchall()}
            cur.execute("SELECT COUNT(*) AS c FROM event_review WHERE event_id=%s", (FALSE_ALARM_EVENT_ID,))
            review_182_before = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM event_review WHERE event_id=%s", (ARCHIVED_EVENT_ID,))
            review_181_before = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task WHERE event_id=%s", (FALSE_ALARM_EVENT_ID,))
            task_182_before = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task WHERE event_id=%s", (ARCHIVED_EVENT_ID,))
            task_181_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM event_review")
            max_review_id = cur.fetchone()["m"]
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM disposal_task")
            max_task_id = cur.fetchone()["m"]
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM task_progress")
            max_progress_id = cur.fetchone()["m"]

        rec.note(
            "前置事件与计数",
            f"- 事件 182：`{json.dumps(events.get(FALSE_ALARM_EVENT_ID), ensure_ascii=False, default=str)}`\n"
            f"- 事件 181：`{json.dumps(events.get(ARCHIVED_EVENT_ID), ensure_ascii=False, default=str)}`\n"
            f"- 事件 182：event_review={review_182_before} disposal_task={task_182_before}\n"
            f"- 事件 181：event_review={review_181_before} disposal_task={task_181_before}\n"
            f"- 全局 max id：review={max_review_id} task={max_task_id} progress={max_progress_id}",
        )
        if not rec.check(
            "前置：事件 182 状态为 false_alarm 且事件 181 状态为 archived",
            events.get(FALSE_ALARM_EVENT_ID, {}).get("status") == "false_alarm"
            and events.get(ARCHIVED_EVENT_ID, {}).get("status") == "archived",
            f"events={events}",
        ):
            return

        # ---- 对 false_alarm 事件 182 再提交 valid ----
        req_182 = {"result": "valid"}
        resp_182 = client.post(f"/events/{FALSE_ALARM_EVENT_ID}/review", json=req_182, headers=headers)
        json_182 = resp_182.json() if resp_182.content else {}
        rec.note(
            "对事件 182（false_alarm）重复复核",
            f"- 请求：`POST {BASE}/events/{FALSE_ALARM_EVENT_ID}/review` "
            f"body=`{json.dumps(req_182, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp_182.status_code}\n```json\n{json.dumps(json_182, ensure_ascii=False, indent=2)}\n```",
        )
        data_182 = json_182.get("data") if isinstance(json_182.get("data"), dict) else {}
        msg_182 = str(json_182.get("message") or "")
        rec.check("事件 182 返回 HTTP 409", resp_182.status_code == 409,
                  f"status={resp_182.status_code} body={resp_182.text[:800]}")
        rec.check("事件 182 返回 code == 40901", json_182.get("code") == 40901,
                  f"code={json_182.get('code')} message={json_182.get('message')}")
        rec.check("事件 182 返回 data.status == false_alarm",
                  data_182.get("status") == "false_alarm", f"data={json_182.get('data')!r}")
        rec.check("事件 182 message 含「该事件已被他人复核」",
                  MSG_KEYWORD in msg_182, f"message={msg_182!r}")

        # ---- 对 archived 事件 181 再提交 valid ----
        req_181 = {"result": "valid"}
        resp_181 = client.post(f"/events/{ARCHIVED_EVENT_ID}/review", json=req_181, headers=headers)
        json_181 = resp_181.json() if resp_181.content else {}
        rec.note(
            "对事件 181（archived）重复复核",
            f"- 请求：`POST {BASE}/events/{ARCHIVED_EVENT_ID}/review` "
            f"body=`{json.dumps(req_181, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp_181.status_code}\n```json\n{json.dumps(json_181, ensure_ascii=False, indent=2)}\n```",
        )
        data_181 = json_181.get("data") if isinstance(json_181.get("data"), dict) else {}
        rec.check("事件 181 返回 HTTP 409", resp_181.status_code == 409,
                  f"status={resp_181.status_code} body={resp_181.text[:800]}")
        rec.check("事件 181 返回 code == 40901", json_181.get("code") == 40901,
                  f"code={json_181.get('code')} message={json_181.get('message')}")
        rec.check("事件 181 返回 data.status == archived",
                  data_181.get("status") == "archived", f"data={json_181.get('data')!r}")

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute("SELECT id, status FROM event WHERE id IN (%s, %s) ORDER BY id",
                        (FALSE_ALARM_EVENT_ID, ARCHIVED_EVENT_ID))
            events_after = {row["id"]: row for row in cur.fetchall()}
            cur.execute("SELECT COUNT(*) AS c FROM event_review WHERE event_id=%s", (FALSE_ALARM_EVENT_ID,))
            review_182_after = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM event_review WHERE event_id=%s", (ARCHIVED_EVENT_ID,))
            review_181_after = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task WHERE event_id=%s", (FALSE_ALARM_EVENT_ID,))
            task_182_after = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM disposal_task WHERE event_id=%s", (ARCHIVED_EVENT_ID,))
            task_181_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM event_review")
            new_max_review_id = cur.fetchone()["m"]
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM disposal_task")
            new_max_task_id = cur.fetchone()["m"]
            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM task_progress")
            new_max_progress_id = cur.fetchone()["m"]

        rec.note(
            "数据库落库结果",
            f"- 事件状态（after）：`{json.dumps(events_after, ensure_ascii=False, default=str)}`\n"
            f"- event_review：182 {review_182_before}->{review_182_after}；181 {review_181_before}->{review_181_after}；"
            f"global max {max_review_id}->{new_max_review_id}\n"
            f"- disposal_task：182 {task_182_before}->{task_182_after}；181 {task_181_before}->{task_181_after}；"
            f"global max {max_task_id}->{new_max_task_id}\n"
            f"- task_progress max：{max_progress_id}->{new_max_progress_id}",
        )
        rec.check("事件 182 状态保持 false_alarm、事件 181 状态保持 archived",
                  events_after.get(FALSE_ALARM_EVENT_ID, {}).get("status") == "false_alarm"
                  and events_after.get(ARCHIVED_EVENT_ID, {}).get("status") == "archived",
                  f"events_after={events_after}")
        rec.check("两事件 event_review 行数与全局最大 id 均不变",
                  review_182_after == review_182_before and review_181_after == review_181_before
                  and new_max_review_id == max_review_id,
                  f"182={review_182_before}->{review_182_after} 181={review_181_before}->{review_181_after} "
                  f"max={max_review_id}->{new_max_review_id}")
        rec.check("两事件 disposal_task 行数与全局最大 id 均不变",
                  task_182_after == task_182_before and task_181_after == task_181_before
                  and new_max_task_id == max_task_id,
                  f"182={task_182_before}->{task_182_after} 181={task_181_before}->{task_181_after} "
                  f"max={max_task_id}->{new_max_task_id}")
        rec.check("未新增 task_progress（全局最大 id 不变）",
                  new_max_progress_id == max_progress_id,
                  f"max={max_progress_id}->{new_max_progress_id}")

        # ---- 详情接口复核 ----
        det_182 = client.get(f"/events/{FALSE_ALARM_EVENT_ID}", headers=headers)
        det_182_json = det_182.json() if det_182.content else {}
        rec.check("GET /events/182 返回 status == false_alarm",
                  det_182.status_code == 200 and _get(det_182_json, "data", "status") == "false_alarm",
                  f"HTTP {det_182.status_code} status={_get(det_182_json, 'data', 'status')}")
        det_181 = client.get(f"/events/{ARCHIVED_EVENT_ID}", headers=headers)
        det_181_json = det_181.json() if det_181.content else {}
        rec.check("GET /events/181 返回 status == archived",
                  det_181.status_code == 200 and _get(det_181_json, "data", "status") == "archived",
                  f"HTTP {det_181.status_code} status={_get(det_181_json, 'data', 'status')}")
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-04-07 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
