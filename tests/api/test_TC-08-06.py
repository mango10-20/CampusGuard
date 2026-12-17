r"""TC-08-06 详情处置记录（API）：终态事件 181（AL-20261216-9201）详情含快照媒体、2 条复核记录，
时间线依次展示复核有效/生成任务/提交反馈/复查通过，任务 71 含反馈与完成进度，快照静态可访问；只读不改库。

断言来源：openspec/specs/history-query/spec.md「历史事件处置结果摘要」、openspec/specs/event-review/spec.md 详情与时间线、
openspec/specs/task-dispatch/spec.md「任务详情」、docs/course/测试用例表.md TC-08-06、tests/CASES.md TC-08-06。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-08-06.py -q
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx
import pymysql

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://127.0.0.1:8000/api/v1"
ROOT_HTTP = "http://127.0.0.1:8000"
REPORT_DIR = ROOT / "tests" / "reports"
RUN_TS = datetime.now().strftime("%Y%m%d_%H%M%S")
REPORT_PATH = REPORT_DIR / f"run_TC-08-06_{RUN_TS}.md"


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
            f"# TC-08-06 执行报告（API） {RUN_TS}",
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


TABLES = [
    "event",
    "event_media",
    "event_review",
    "disposal_task",
    "disposal_feedback",
    "task_progress",
    "system_log",
]


def _table_stats(cur):
    out = {}
    for t in TABLES:
        cur.execute(f"SELECT COUNT(*) AS c FROM {t}")
        c = cur.fetchone()["c"]
        cur.execute(f"SELECT COALESCE(MAX(id), 0) AS m FROM {t}")
        m = cur.fetchone()["m"]
        out[t] = (c, m)
    return out


def test_TC_08_06_history_detail():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-08-06.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    root_client = httpx.Client(base_url=ROOT_HTTP, timeout=15.0)
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            stats_before = _table_stats(cur)

        login = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        login_json = login.json() if login.content else {}
        token = (login_json.get("data") or {}).get("token") or ""
        headers = {"Authorization": f"Bearer {token}"}
        rec.note(
            "前置：admin 登录与只读基线",
            f"- 登录 HTTP {login.status_code} / code={login_json.get('code')} / token 非空={bool(token)}\n"
            f"- 表计数/最大 id：{stats_before}",
        )
        rec.check(
            "前置：admin 登录成功",
            login.status_code == 200 and login_json.get("code") == 0 and bool(token),
            f"status={login.status_code} body={login.text[:200]}",
        )

        # ① 详情
        r1 = client.get("/events/181", headers=headers)
        j1 = r1.json() if r1.content else {}
        d1 = j1.get("data") or {}
        media1 = d1.get("media") or []
        reviews1 = d1.get("reviews") or []
        rec.note(
            "① GET /events/181",
            f"- HTTP {r1.status_code} / code={j1.get('code')}\n"
            f"- id={d1.get('id')} eventNo={d1.get('eventNo')} status={d1.get('status')} statusLabel={d1.get('statusLabel')} snapshotUrl={d1.get('snapshotUrl')}\n"
            f"- media={media1}\n"
            f"- reviews={[(rv.get('reviewType'), rv.get('result'), rv.get('note'), rv.get('reviewerName'), rv.get('staffName')) for rv in reviews1]}",
        )
        rec.check(
            "① 详情 HTTP 200 / code=0，事件 181 archived/已归档且 snapshotUrl 正确",
            r1.status_code == 200
            and j1.get("code") == 0
            and d1.get("id") == 181
            and d1.get("eventNo") == "AL-20261216-9201"
            and d1.get("status") == "archived"
            and d1.get("statusLabel") == "已归档"
            and d1.get("snapshotUrl") == "/static/snapshots/AL-20261216-9201.svg",
            f"status={r1.status_code} body={r1.text[:400]}",
        )
        rec.check(
            "① media 恰 1 条快照：mediaType=snapshot / path=snapshots/AL-20261216-9201.svg / url=/static/snapshots/AL-20261216-9201.svg / offsetSec=0",
            len(media1) == 1
            and media1[0].get("mediaType") == "snapshot"
            and media1[0].get("path") == "snapshots/AL-20261216-9201.svg"
            and media1[0].get("url") == "/static/snapshots/AL-20261216-9201.svg"
            and media1[0].get("offsetSec") == 0,
            f"media={media1}",
        )
        rec.check(
            "① reviews 恰 2 条按 reviewedAt 倒序：recheck/pass「现场处置到位，同意归档」张伟/王强，initial/valid「复核有效，系统按区域自动派发」",
            len(reviews1) == 2
            and reviews1[0].get("reviewType") == "recheck"
            and reviews1[0].get("result") == "pass"
            and reviews1[0].get("note") == "现场处置到位，同意归档"
            and reviews1[0].get("reviewerName") == "张伟"
            and reviews1[0].get("staffName") == "王强"
            and reviews1[1].get("reviewType") == "initial"
            and reviews1[1].get("result") == "valid"
            and reviews1[1].get("note") == "复核有效，系统按区域自动派发",
            f"reviews={reviews1}",
        )

        # ② 时间线
        r2 = client.get("/events/181/timeline", headers=headers)
        j2 = r2.json() if r2.content else {}
        items2 = (j2.get("data") or {}).get("items") or []
        rec.note(
            "② GET /events/181/timeline",
            f"- HTTP {r2.status_code} / code={j2.get('code')}\n"
            f"- items={[(it.get('type'), it.get('title'), it.get('content')) for it in items2]}",
        )
        rec.check(
            "② 时间线 HTTP 200 / code=0，恰 4 条：review/task/feedback/review 标题依次 复核有效/生成处置任务/提交处置反馈/复查通过",
            r2.status_code == 200
            and j2.get("code") == 0
            and len(items2) == 4
            and [it.get("type") for it in items2] == ["review", "task", "feedback", "review"]
            and [it.get("title") for it in items2] == ["复核有效", "生成处置任务", "提交处置反馈", "复查通过"],
            f"status={r2.status_code} items={items2}",
        )
        rec.check(
            "② 任务条含 TK-20261216-9005，反馈条含完整现场情况正文，末条复查意见=现场处置到位，同意归档",
            len(items2) == 4
            and "TK-20261216-9005" in (items2[1].get("content") or "")
            and items2[2].get("content") == "实验室通风橱附近发现焦糊味，已切断电源并通知后勤维修"
            and items2[3].get("content") == "现场处置到位，同意归档",
            f"items={items2}",
        )

        # ③ 快照静态可访问
        r3 = root_client.get("/static/snapshots/AL-20261216-9201.svg")
        rec.note("③ 快照静态访问", f"- GET /static/snapshots/AL-20261216-9201.svg -> HTTP {r3.status_code} / 字节数={len(r3.content)}")
        rec.check(
            "③ 快照静态地址 HTTP 200 且内容非空",
            r3.status_code == 200 and len(r3.content) > 0,
            f"status={r3.status_code} len={len(r3.content)}",
        )

        # ④ 任务 71
        r4 = client.get("/tasks/71", headers=headers)
        j4 = r4.json() if r4.content else {}
        d4 = j4.get("data") or {}
        fbs4 = d4.get("feedbacks") or []
        prog4 = d4.get("progress") or []
        rec.note(
            "④ GET /tasks/71",
            f"- HTTP {r4.status_code} / code={j4.get('code')} / status={d4.get('status')}\n"
            f"- feedbacks={[(fb.get('content'), fb.get('result')) for fb in fbs4]}\n"
            f"- progress actions={[pr.get('action') for pr in prog4]}",
        )
        rec.check(
            "④ 任务 71 done，feedbacks 恰 1 条且 content/result 正确，progress 4 条末条 action=complete",
            r4.status_code == 200
            and j4.get("code") == 0
            and d4.get("status") == "done"
            and len(fbs4) == 1
            and fbs4[0].get("content") == "实验室通风橱附近发现焦糊味，已切断电源并通知后勤维修"
            and fbs4[0].get("result") == "已断电并通知维修"
            and len(prog4) == 4
            and prog4[-1].get("action") == "complete",
            f"status={r4.status_code} body={r4.text[:400]}",
        )

        # ---- 数据库只读核对 ----
        with conn.cursor() as cur:
            stats_after = _table_stats(cur)
        rec.note("数据库只读核对", f"- 执行前/后：{stats_before} -> {stats_after}")
        rec.check(
            "DB：7 张表计数与最大 id 均不变（只读查询）",
            stats_after == stats_before,
            f"before={stats_before} after={stats_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            conn.close()
        client.close()
        root_client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-08-06(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
