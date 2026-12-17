r"""TC-08-01 终态筛选（API）：terminal=true 只返回 archived/false_alarm，按时间倒序分页，
并验证状态/事件类型/时间范围组合筛选与 disposalResult；成功查询写 event.history_query 日志（收尾清理）。

断言来源：openspec/specs/history-query/spec.md「终态历史事件筛选」「历史事件处置结果摘要」、
docs/course/测试用例表.md TC-08-01、tests/CASES.md TC-08-01。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-08-01.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-08-01_{RUN_TS}.md"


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
            f"# TC-08-01 执行报告（API） {RUN_TS}",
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


def _log_detail(raw):
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8", errors="replace")
    if isinstance(raw, str):
        try:
            return json.loads(raw) or {}
        except Exception:
            return {}
    return raw or {}


def test_TC_08_01_terminal_filter():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-08-01.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    log_count_base = log_max_base = None
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM event")
            event_count_base = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM event")
            event_max_base = cur.fetchone()["m"]
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_base = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_base = cur.fetchone()["m"]

        login = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        login_json = login.json() if login.content else {}
        token = (login_json.get("data") or {}).get("token") or ""
        headers = {"Authorization": f"Bearer {token}"}
        rec.note(
            "前置：admin 登录与基线",
            f"- 登录 HTTP {login.status_code} / code={login_json.get('code')} / token 非空={bool(token)}\n"
            f"- event 计数/最大 id：{event_count_base}/{event_max_base}；system_log 计数/最大 id：{log_count_base}/{log_max_base}",
        )
        rec.check(
            "前置：admin 登录成功（HTTP 200 / code=0 / token 非空）",
            login.status_code == 200 and login_json.get("code") == 0 and bool(token),
            f"status={login.status_code} body={login.text[:200]}",
        )

        # ① 全部终态
        r1 = client.get("/events", params={"terminal": "true", "page": 1, "size": 20}, headers=headers)
        j1 = r1.json() if r1.content else {}
        d1 = j1.get("data") or {}
        items1 = d1.get("items") or []
        ids1 = [it.get("id") for it in items1]
        statuses1 = [it.get("status") for it in items1]
        rec.note(
            "① GET /events?terminal=true&page=1&size=20",
            f"- HTTP {r1.status_code} / code={j1.get('code')} / total={d1.get('total')} / page={d1.get('page')} / size={d1.get('size')}\n"
            f"- ids={ids1} statuses={statuses1}\n"
            f"- disposalResults={[it.get('disposalResult') for it in items1]}",
        )
        rec.check(
            "① HTTP 200 / code=0 / total=3 / page=1 / size=20",
            r1.status_code == 200 and j1.get("code") == 0 and d1.get("total") == 3 and d1.get("page") == 1 and d1.get("size") == 20,
            f"status={r1.status_code} body={r1.text[:400]}",
        )
        rec.check(
            "① items 恰 3 条且 id 顺序 [180,181,182]（startTime 倒序）",
            ids1 == [180, 181, 182],
            f"ids={ids1}",
        )
        rec.check(
            "① 每条 status ∈ {archived,false_alarm}，不含非终态",
            len(items1) == 3
            and all(s in ("archived", "false_alarm") for s in statuses1)
            and not any(s in ("pending", "pending_dispatch", "pending_accept", "processing", "pending_recheck") for s in statuses1),
            f"statuses={statuses1}",
        )
        by_id = {it.get("id"): it for it in items1}
        rec.check(
            "① 每条含字符串 disposalResult（181=现场处置到位，同意归档；182=学生蹲下系鞋带，非跌倒）",
            all(isinstance(it.get("disposalResult"), str) and it.get("disposalResult") for it in items1)
            and by_id.get(181, {}).get("disposalResult") == "现场处置到位，同意归档"
            and by_id.get(182, {}).get("disposalResult") == "学生蹲下系鞋带，非跌倒",
            f"181={by_id.get(181, {}).get('disposalResult')!r} 182={by_id.get(182, {}).get('disposalResult')!r}",
        )

        # ② status=archived
        r2 = client.get("/events", params={"terminal": "true", "status": "archived"}, headers=headers)
        j2 = r2.json() if r2.content else {}
        d2 = j2.get("data") or {}
        items2 = d2.get("items") or []
        rec.note(
            "② GET /events?terminal=true&status=archived",
            f"- HTTP {r2.status_code} / code={j2.get('code')} / total={d2.get('total')} / ids={[it.get('id') for it in items2]} / statuses={[it.get('status') for it in items2]}",
        )
        rec.check(
            "② HTTP 200 / code=0 / total=2 / ids=[180,181] / 每条 archived",
            r2.status_code == 200
            and j2.get("code") == 0
            and d2.get("total") == 2
            and [it.get("id") for it in items2] == [180, 181]
            and all(it.get("status") == "archived" for it in items2),
            f"status={r2.status_code} body={r2.text[:400]}",
        )

        # ③ status=false_alarm
        r3 = client.get("/events", params={"terminal": "true", "status": "false_alarm"}, headers=headers)
        j3 = r3.json() if r3.content else {}
        d3 = j3.get("data") or {}
        items3 = d3.get("items") or []
        rec.note(
            "③ GET /events?terminal=true&status=false_alarm",
            f"- HTTP {r3.status_code} / code={j3.get('code')} / total={d3.get('total')} / ids={[it.get('id') for it in items3]}",
        )
        rec.check(
            "③ HTTP 200 / code=0 / total=1 / id=182 / status=false_alarm",
            r3.status_code == 200
            and j3.get("code") == 0
            and d3.get("total") == 1
            and len(items3) == 1
            and items3[0].get("id") == 182
            and items3[0].get("status") == "false_alarm",
            f"status={r3.status_code} body={r3.text[:400]}",
        )

        # ④ eventType=fall
        r4 = client.get("/events", params={"terminal": "true", "eventType": "fall"}, headers=headers)
        j4 = r4.json() if r4.content else {}
        d4 = j4.get("data") or {}
        items4 = d4.get("items") or []
        rec.note(
            "④ GET /events?terminal=true&eventType=fall",
            f"- HTTP {r4.status_code} / code={j4.get('code')} / total={d4.get('total')} / ids={[it.get('id') for it in items4]} / types={[it.get('eventType') for it in items4]}",
        )
        rec.check(
            "④ HTTP 200 / code=0 / total=1 / id=182 / eventType=fall",
            r4.status_code == 200
            and j4.get("code") == 0
            and d4.get("total") == 1
            and len(items4) == 1
            and items4[0].get("id") == 182
            and items4[0].get("eventType") == "fall",
            f"status={r4.status_code} body={r4.text[:400]}",
        )

        # ⑤ 时间范围闭区间
        r5 = client.get(
            "/events",
            params={"terminal": "true", "startTime": "2026-12-16T12:00:00", "endTime": "2026-12-16T13:30:00"},
            headers=headers,
        )
        j5 = r5.json() if r5.content else {}
        d5 = j5.get("data") or {}
        items5 = d5.get("items") or []
        rec.note(
            "⑤ GET /events?terminal=true&startTime=2026-12-16T12:00:00&endTime=2026-12-16T13:30:00",
            f"- HTTP {r5.status_code} / code={j5.get('code')} / total={d5.get('total')} / ids={[it.get('id') for it in items5]} / starts={[it.get('startTime') for it in items5]}",
        )
        rec.check(
            "⑤ HTTP 200 / code=0 / total=1 / id=180",
            r5.status_code == 200
            and j5.get("code") == 0
            and d5.get("total") == 1
            and len(items5) == 1
            and items5[0].get("id") == 180,
            f"status={r5.status_code} body={r5.text[:400]}",
        )

        # ⑥ 分页
        r6 = client.get("/events", params={"terminal": "true", "page": 2, "size": 2}, headers=headers)
        j6 = r6.json() if r6.content else {}
        d6 = j6.get("data") or {}
        items6 = d6.get("items") or []
        rec.note(
            "⑥ GET /events?terminal=true&page=2&size=2",
            f"- HTTP {r6.status_code} / code={j6.get('code')} / total={d6.get('total')} / page={d6.get('page')} / size={d6.get('size')} / ids={[it.get('id') for it in items6]}",
        )
        rec.check(
            "⑥ HTTP 200 / code=0 / total=3 / page=2 / size=2 / items 恰 1 条且 id=182",
            r6.status_code == 200
            and j6.get("code") == 0
            and d6.get("total") == 3
            and d6.get("page") == 2
            and d6.get("size") == 2
            and [it.get("id") for it in items6] == [182],
            f"status={r6.status_code} body={r6.text[:400]}",
        )

        # ---- DB 断言 ----
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM event")
            event_count_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM event")
            event_max_after = cur.fetchone()["m"]
            cur.execute(
                "SELECT id, module, action, target_type, target_id, user_id, success, detail FROM system_log WHERE id > %s ORDER BY id",
                (log_max_base,),
            )
            new_logs = cur.fetchall()
        rec.note(
            "数据库：event 与 system_log 变化",
            f"- event 计数/最大 id：{event_count_base}/{event_max_base} -> {event_count_after}/{event_max_after}\n"
            f"- 新增 system_log {len(new_logs)} 行：{[(r['module'], r['action'], r['user_id'], r['target_type'], r['target_id'], r['success']) for r in new_logs]}",
        )
        rec.check(
            "DB：event 总数与最大 id 不变",
            event_count_after == event_count_base and event_max_after == event_max_base,
            f"event {event_count_base}/{event_max_base} -> {event_count_after}/{event_max_after}",
        )
        history_logs = [r for r in new_logs if r["action"] == "event.history_query"]
        rec.check(
            "DB：6 次成功终态查询各写 1 行 event.history_query（module=event/target_type=event_query/target_id NULL/user_id=1/success=1）",
            len(new_logs) == 6
            and len(history_logs) == 6
            and all(
                r["module"] == "event"
                and r["target_type"] == "event_query"
                and r["target_id"] is None
                and r["user_id"] == 1
                and r["success"] == 1
                for r in history_logs
            ),
            f"new_logs={[(r['action'], r['module'], r['target_type'], r['target_id'], r['user_id'], r['success']) for r in new_logs]}",
        )
        details = [_log_detail(r["detail"]) for r in history_logs]
        rec.check(
            "DB：6 行日志 detail 均含 total/page/size",
            len(details) == 6
            and all(isinstance(d, dict) and "total" in d and "page" in d and "size" in d for d in details),
            f"details={details}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            try:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM system_log WHERE id > %s AND action='event.history_query'", (log_max_base,))
                    cur.execute("SELECT COUNT(*) AS c FROM system_log")
                    log_count_cleanup = cur.fetchone()["c"]
                    cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
                    log_max_cleanup = cur.fetchone()["m"]
                rec.check(
                    "收尾：删除本次历史查询日志后 system_log 计数与最大 id 恢复执行前",
                    log_count_cleanup == log_count_base and log_max_cleanup == log_max_base,
                    f"log {log_count_base}/{log_max_base} -> {log_count_cleanup}/{log_max_cleanup}",
                )
            except Exception:
                pass
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-08-01(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
