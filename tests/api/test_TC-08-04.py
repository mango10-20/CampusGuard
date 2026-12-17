r"""TC-08-04 岗位账号区域边界（API）：post-lab（区域 2）终态查询只返回本区域事件 181，
false_alarm 终态返回空；admin 可见多区域 3 条；未登录 401/40101；查询日志归属与 detail.total 正确。

断言来源：openspec/specs/history-query/spec.md「终态历史事件筛选 / 岗位账号终态查询只返回本区域事件 / 未登录与缺权限」
「历史查询操作日志 / 岗位账号查询日志归属本人」、docs/course/测试用例表.md TC-08-04、tests/CASES.md TC-08-04。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-08-04.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-08-04_{RUN_TS}.md"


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
            f"# TC-08-04 执行报告（API） {RUN_TS}",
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


def test_TC_08_04_post_area_boundary():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-08-04.py -q"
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

        admin_login = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        admin_json = admin_login.json() if admin_login.content else {}
        admin_token = (admin_json.get("data") or {}).get("token") or ""
        admin_headers = {"Authorization": f"Bearer {admin_token}"}
        lab_login = client.post("/auth/login", json={"username": "post-lab", "password": "Post@123"})
        lab_json = lab_login.json() if lab_login.content else {}
        lab_token = (lab_json.get("data") or {}).get("token") or ""
        lab_headers = {"Authorization": f"Bearer {lab_token}"}
        rec.note(
            "前置：admin 与 post-lab 登录",
            f"- admin HTTP {admin_login.status_code} / code={admin_json.get('code')} / token 非空={bool(admin_token)}\n"
            f"- post-lab HTTP {lab_login.status_code} / code={lab_json.get('code')} / token 非空={bool(lab_token)} / areaId={(lab_json.get('data') or {}).get('user', {}).get('areaId')}\n"
            f"- 基线：event {event_count_base}/{event_max_base}，system_log {log_count_base}/{log_max_base}",
        )
        rec.check(
            "前置：admin 与 post-lab 登录成功（post-lab user id=3 / areaId=2）",
            admin_login.status_code == 200 and admin_json.get("code") == 0 and bool(admin_token)
            and lab_login.status_code == 200 and lab_json.get("code") == 0 and bool(lab_token)
            and (lab_json.get("data") or {}).get("user", {}).get("id") == 3
            and (lab_json.get("data") or {}).get("user", {}).get("areaId") == 2,
            f"admin={admin_login.status_code} lab={lab_login.status_code} body={lab_login.text[:300]}",
        )

        # ① post-lab 全部终态
        r1 = client.get("/events", params={"terminal": "true"}, headers=lab_headers)
        j1 = r1.json() if r1.content else {}
        d1 = j1.get("data") or {}
        items1 = d1.get("items") or []
        ids1 = [it.get("id") for it in items1]
        rec.note(
            "① post-lab GET /events?terminal=true",
            f"- HTTP {r1.status_code} / code={j1.get('code')} / total={d1.get('total')} / ids={ids1} / cameras={[it.get('cameraId') for it in items1]} / statuses={[it.get('status') for it in items1]} / disposalResult={[it.get('disposalResult') for it in items1]}",
        )
        rec.check(
            "① HTTP 200 / code=0 / total=1 / 仅 id=181（cameraId=2、archived、disposalResult=现场处置到位，同意归档），不含 180/182",
            r1.status_code == 200
            and j1.get("code") == 0
            and d1.get("total") == 1
            and ids1 == [181]
            and items1[0].get("cameraId") == 2
            and items1[0].get("status") == "archived"
            and items1[0].get("disposalResult") == "现场处置到位，同意归档",
            f"status={r1.status_code} body={r1.text[:400]}",
        )

        # ② post-lab false_alarm 终态
        r2 = client.get("/events", params={"terminal": "true", "status": "false_alarm"}, headers=lab_headers)
        j2 = r2.json() if r2.content else {}
        d2 = j2.get("data") or {}
        items2 = d2.get("items") or []
        rec.note(
            "② post-lab GET /events?terminal=true&status=false_alarm",
            f"- HTTP {r2.status_code} / code={j2.get('code')} / total={d2.get('total')} / items={items2}",
        )
        rec.check(
            "② HTTP 200 / code=0 / total=0 / items=[]",
            r2.status_code == 200 and j2.get("code") == 0 and d2.get("total") == 0 and items2 == [],
            f"status={r2.status_code} body={r2.text[:400]}",
        )

        # ③ admin 全部终态（跨区域）
        r3 = client.get("/events", params={"terminal": "true", "page": 1, "size": 20}, headers=admin_headers)
        j3 = r3.json() if r3.content else {}
        d3 = j3.get("data") or {}
        items3 = d3.get("items") or []
        ids3 = [it.get("id") for it in items3]
        cameras3 = {it.get("cameraId") for it in items3}
        rec.note(
            "③ admin GET /events?terminal=true&page=1&size=20",
            f"- HTTP {r3.status_code} / code={j3.get('code')} / total={d3.get('total')} / ids={ids3} / cameras={sorted(cameras3)}",
        )
        rec.check(
            "③ HTTP 200 / code=0 / total=3 / cameraId 集合 {4,2,3}（跨区域可见多条终态）",
            r3.status_code == 200
            and j3.get("code") == 0
            and d3.get("total") == 3
            and ids3 == [180, 181, 182]
            and cameras3 == {4, 2, 3},
            f"status={r3.status_code} body={r3.text[:400]}",
        )

        # ④ 未登录
        r4 = client.get("/events", params={"terminal": "true"})
        j4 = r4.json() if r4.content else {}
        rec.note(
            "④ 不带 token GET /events?terminal=true",
            f"- HTTP {r4.status_code} / code={j4.get('code')} / message={j4.get('message')} / data={j4.get('data')}",
        )
        rec.check(
            "④ HTTP 401 / code=40101 / data=null",
            r4.status_code == 401 and j4.get("code") == 40101 and j4.get("data") is None,
            f"status={r4.status_code} body={r4.text[:300]}",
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
            "数据库：event 与历史查询日志",
            f"- event 计数/最大 id：{event_count_base}/{event_max_base} -> {event_count_after}/{event_max_after}\n"
            f"- 新增 system_log {len(new_logs)} 行：{[(r['module'], r['action'], r['user_id'], r['success'], _log_detail(r['detail']).get('total')) for r in new_logs]}",
        )
        rec.check(
            "DB：event 总数与最大 id 不变",
            event_count_after == event_count_base and event_max_after == event_max_base,
            f"event {event_count_base}/{event_max_base} -> {event_count_after}/{event_max_after}",
        )
        history_logs = [r for r in new_logs if r["action"] == "event.history_query"]
        lab_logs = [r for r in history_logs if r["user_id"] == 3]
        admin_logs = [r for r in history_logs if r["user_id"] == 1]
        lab_totals = sorted(_log_detail(r["detail"]).get("total") for r in lab_logs)
        admin_totals = [_log_detail(r["detail"]).get("total") for r in admin_logs]
        rec.check(
            "DB：3 次成功查询各写 1 行 event.history_query；post-lab 2 行 user_id=3 且 detail.total 为 [0,1]；admin 1 行 user_id=1 且 detail.total=3；未认证不写日志",
            len(new_logs) == 3
            and len(history_logs) == 3
            and len(lab_logs) == 2
            and lab_totals == [0, 1]
            and len(admin_logs) == 1
            and admin_totals == [3]
            and all(r["module"] == "event" and r["target_type"] == "event_query" and r["target_id"] is None and r["success"] == 1 for r in history_logs),
            f"new_logs={[(r['action'], r['user_id'], _log_detail(r['detail']).get('total')) for r in new_logs]}",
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

    assert rec.failed == 0, f"TC-08-04(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
