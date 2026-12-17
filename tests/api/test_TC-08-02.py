r"""TC-08-02 终态加非终态状态（API）：terminal=true 且 status 为非终态（pending/processing/pending_recheck）
返回 HTTP 400 / code=40001「参数校验失败：历史查询仅支持终态事件」/ data=null，不写历史查询日志、不改数据。

断言来源：openspec/specs/history-query/spec.md「终态历史事件筛选」「历史查询操作日志」、
docs/course/测试用例表.md TC-08-02、tests/CASES.md TC-08-02。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-08-02.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-08-02_{RUN_TS}.md"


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
            f"# TC-08-02 执行报告（API） {RUN_TS}",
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


def test_TC_08_02_terminal_non_terminal_status():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-08-02.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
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
            "前置：admin 登录成功，baseline event 13 条（system_log 以执行前快照为基线）",
            login.status_code == 200 and login_json.get("code") == 0 and bool(token)
            and event_count_base == 13 and log_count_base >= 126,
            f"status={login.status_code} events={event_count_base} logs={log_count_base}",
        )

        expected_msg = "参数校验失败：历史查询仅支持终态事件"
        cases = [
            ("①", "pending"),
            ("②", "processing"),
            ("③", "pending_recheck"),
        ]
        results = []
        for tag, st in cases:
            r = client.get("/events", params={"terminal": "true", "status": st}, headers=headers)
            j = r.json() if r.content else {}
            results.append((tag, st, r.status_code, j))
        rec.note(
            "终态查询携带非终态 status",
            "\n".join(f"- {tag} terminal=true&status={st}：HTTP {code} / code={j.get('code')} / message={j.get('message')} / data={j.get('data')}"
                      for tag, st, code, j in results),
        )
        for tag, st, code, j in results:
            rec.check(
                f"{tag} terminal=true&status={st}：HTTP 400 / code=40001 / message「{expected_msg}」/ data=null",
                code == 400
                and j.get("code") == 40001
                and j.get("message") == expected_msg
                and j.get("data") is None,
                f"status={code} body={str(j)[:300]}",
            )

        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM event")
            event_count_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM event")
            event_max_after = cur.fetchone()["m"]
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_after = cur.fetchone()["m"]
            cur.execute("SELECT COUNT(*) AS c FROM system_log WHERE id > %s", (log_max_base,))
            new_log_rows = cur.fetchone()["c"]
        rec.note(
            "数据库：失败请求前后计数",
            f"- event 计数/最大 id：{event_count_base}/{event_max_base} -> {event_count_after}/{event_max_after}\n"
            f"- system_log 计数/最大 id：{log_count_base}/{log_max_base} -> {log_count_after}/{log_max_after}；新增日志行 {new_log_rows}",
        )
        rec.check(
            "DB：event 总数与最大 id 不变",
            event_count_after == event_count_base and event_max_after == event_max_base,
            f"event {event_count_base}/{event_max_base} -> {event_count_after}/{event_max_after}",
        )
        rec.check(
            "DB：system_log 总数/最大 id 不变（失败请求不写历史查询日志）",
            log_count_after == log_count_base and log_max_after == log_max_base and new_log_rows == 0,
            f"log {log_count_base}/{log_max_base} -> {log_count_after}/{log_max_after} new={new_log_rows}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-08-02(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
