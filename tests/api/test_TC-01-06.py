r"""TC-01-06 连续失败锁定（API 部分）：5 次错误触发 42301、锁定期内正确密码仍拒绝、
成功清零、到期后可重新登录。

断言来源：openspec/specs/user-auth/spec.md「连续登录失败锁定」全部 4 个 Scenario、
docs/04-接口契约.md §1.2 错误码 42301、docs/course/测试用例表.md TC-01-06。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-01-06.py -q
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx
import pymysql

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://127.0.0.1:8000/api/v1"
REPORT_DIR = ROOT / "tests" / "reports"
RUN_TS = datetime.now().strftime("%Y%m%d_%H%M%S")
REPORT_PATH = REPORT_DIR / f"run_TC-01-06_{RUN_TS}.md"

WRONG_PASSWORD = "Wrong@12345"
LOCKED_USER = "admin01"
LOCKED_PASSWORD = "Admin@123"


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
            f"# TC-01-06 执行报告（API） {RUN_TS}",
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


def _fetch_user(cur, username):
    cur.execute(
        "SELECT id, username, status, fail_count, locked_until, deleted_at, last_login_at "
        "FROM user WHERE username=%s",
        (username,),
    )
    return cur.fetchone()


def _parse_iso_with_tz(value):
    """解析带时区的 ISO 8601 字符串，失败返回 None。"""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt


def _same_moment(returned_dt, db_dt):
    """响应中的带时区时间与库中 naive 本地时间是否为同一时刻（差值 < 2 秒）。"""
    if returned_dt is None or db_dt is None:
        return False
    db_aware = db_dt.replace(tzinfo=returned_dt.tzinfo)
    return abs((db_aware - returned_dt).total_seconds()) < 2


def test_TC_01_06_login_lock():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-01-06.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            locked_before = _fetch_user(cur, LOCKED_USER)

        rec.note(
            "前置：账号基线",
            "- user(admin01)：`" + json.dumps(locked_before, ensure_ascii=False, default=str) + "`",
        )
        rec.check(
            "前置：admin01 启用未锁定且 fail_count=0",
            locked_before is not None
            and locked_before["id"] == 16
            and locked_before["status"] == 1
            and locked_before["fail_count"] == 0
            and locked_before["locked_until"] is None
            and locked_before["deleted_at"] is None,
            f"admin01_before={locked_before}",
        )

        # ---- ① admin01 连续 4 次错误密码：40101，计数累加且不锁定 ----
        fail4_log = []
        for i in range(1, 5):
            body = {"username": LOCKED_USER, "password": WRONG_PASSWORD}
            resp = client.post("/auth/login", json=body)
            resp_json = resp.json() if resp.content else {}
            with conn.cursor() as cur:
                row = _fetch_user(cur, LOCKED_USER)
            fail4_log.append(
                f"- 第 {i} 次：HTTP {resp.status_code} code={resp_json.get('code')} "
                f"fail_count={row['fail_count']} locked_until={row['locked_until']} "
                f"message={resp_json.get('message')!r}"
            )
            rec.check(
                f"第 {i} 次错误密码 HTTP 401 / code=40101 / data=null / message=用户名或密码错误",
                resp.status_code == 401
                and resp_json.get("code") == 40101
                and resp_json.get("data") is None
                and resp_json.get("message") == "用户名或密码错误",
                f"status={resp.status_code} body={resp.text[:500]}",
            )
            rec.check(
                f"第 {i} 次错误密码后 admin01.fail_count == {i} 且 locked_until 仍为 NULL",
                row is not None
                and row["fail_count"] == i
                and row["locked_until"] is None,
                f"fail_count={row['fail_count'] if row else None} locked_until={row['locked_until'] if row else None}",
            )
        rec.note("① 连续 4 次错误密码的响应与库状态", "\n".join(fail4_log))

        # ---- ② 第 5 次错误密码：423 / 42301 / lockedUntil / 锁定 10 分钟 ----
        before5 = datetime.now(timezone.utc)
        body5 = {"username": LOCKED_USER, "password": WRONG_PASSWORD}
        resp5 = client.post("/auth/login", json=body5)
        after5 = datetime.now(timezone.utc)
        resp5_json = resp5.json() if resp5.content else {}
        data5 = resp5_json.get("data")
        locked_iso = data5.get("lockedUntil") if isinstance(data5, dict) else None
        locked_dt = _parse_iso_with_tz(locked_iso)
        rec.note(
            "② 第 5 次错误密码请求与响应",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(body5, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp5.status_code}\n```json\n{json.dumps(resp5_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check("第 5 次错误密码 HTTP 423", resp5.status_code == 423,
                  f"status={resp5.status_code} body={resp5.text[:600]}")
        rec.check("第 5 次错误密码 code == 42301", resp5_json.get("code") == 42301,
                  f"code={resp5_json.get('code')} message={resp5_json.get('message')!r}")
        rec.check(
            "第 5 次响应的 data.lockedUntil 为带时区 ISO 8601 且不含 token",
            isinstance(data5, dict)
            and locked_dt is not None
            and locked_dt.tzinfo is not None
            and "token" not in data5,
            f"data={data5!r}",
        )
        rec.check(
            "data.lockedUntil 不早于当前时间 +10 分钟（位于请求前 now+9min 与请求后 now+11min 之间）",
            locked_dt is not None
            and locked_dt >= before5 + timedelta(minutes=9)
            and locked_dt <= after5 + timedelta(minutes=11),
            f"lockedUntil={locked_iso} now_before={before5.isoformat()}",
        )
        msg5 = resp5_json.get("message") or ""
        rec.check(
            "message 含「锁定」并含剩余分钟数（匹配 \\d+\\s*分钟）",
            "锁定" in msg5 and re.search(r"\d+\s*分钟", msg5) is not None,
            f"message={msg5!r}",
        )
        with conn.cursor() as cur:
            row5 = _fetch_user(cur, LOCKED_USER)
        locked_db = row5["locked_until"] if row5 else None
        rec.note(
            "② 第 5 次错误密码后的 admin01 库记录",
            "- user(admin01)：`" + json.dumps(row5, ensure_ascii=False, default=str) + "`",
        )
        rec.check(
            "库中 admin01.fail_count == 5 且 locked_until 非空",
            row5 is not None and row5["fail_count"] == 5 and locked_db is not None,
            f"fail_count={row5['fail_count'] if row5 else None} locked_until={locked_db}",
        )
        rec.check(
            "响应 data.lockedUntil 与库中 locked_until 为同一时刻",
            _same_moment(locked_dt, locked_db),
            f"response={locked_iso} db={locked_db}",
        )

        # ---- ③ 锁定期内正确密码仍返回 42301，不签发 token ----
        body_correct = {"username": LOCKED_USER, "password": LOCKED_PASSWORD}
        resp_lock = client.post("/auth/login", json=body_correct)
        resp_lock_json = resp_lock.json() if resp_lock.content else {}
        data_lock = resp_lock_json.get("data")
        lock_iso = data_lock.get("lockedUntil") if isinstance(data_lock, dict) else None
        lock_dt = _parse_iso_with_tz(lock_iso)
        rec.note(
            "③ 锁定期内正确密码请求与响应",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(body_correct, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp_lock.status_code}\n```json\n{json.dumps(resp_lock_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check("锁定期内正确密码 HTTP 423", resp_lock.status_code == 423,
                  f"status={resp_lock.status_code} body={resp_lock.text[:600]}")
        rec.check("锁定期内正确密码 code == 42301", resp_lock_json.get("code") == 42301,
                  f"code={resp_lock_json.get('code')}")
        rec.check(
            "锁定期内响应不签发 token（data 无 token 字段）",
            isinstance(data_lock, dict) and "token" not in data_lock,
            f"data={data_lock!r}",
        )
        rec.check(
            "锁定期内响应 data.lockedUntil 与库中 locked_until 一致",
            lock_dt is not None and _same_moment(lock_dt, locked_db),
            f"response={lock_iso} db={locked_db}",
        )
        with conn.cursor() as cur:
            row_lock = _fetch_user(cur, LOCKED_USER)
        rec.check(
            "锁定期内正确密码后 admin01.fail_count 仍为 5 且 locked_until 不变",
            row_lock is not None
            and row_lock["fail_count"] == 5
            and row_lock["locked_until"] is not None
            and locked_db is not None
            and abs((row_lock["locked_until"] - locked_db).total_seconds()) < 1,
            f"fail_count={row_lock['fail_count'] if row_lock else None} "
            f"locked_until={row_lock['locked_until'] if row_lock else None}",
        )

        # ---- ④ 锁定到期后可重新登录，失败计数从 0 重新累计 ----
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE user SET locked_until = NOW() - INTERVAL 1 MINUTE WHERE username=%s",
                (LOCKED_USER,),
            )
            expired_row = _fetch_user(cur, LOCKED_USER)
        rec.note(
            "④ 将 admin01.locked_until 置为 1 分钟前后的库记录",
            "- user(admin01)：`" + json.dumps(expired_row, ensure_ascii=False, default=str) + "`",
        )
        resp_expired_wrong = client.post(
            "/auth/login", json={"username": LOCKED_USER, "password": WRONG_PASSWORD}
        )
        exp_wrong_json = resp_expired_wrong.json() if resp_expired_wrong.content else {}
        with conn.cursor() as cur:
            row_after_expired_wrong = _fetch_user(cur, LOCKED_USER)
        rec.note(
            "④ 锁定到期后错误密码请求与响应",
            f"- 响应：HTTP {resp_expired_wrong.status_code}\n```json\n{json.dumps(exp_wrong_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "④ 到期后错误密码返回 HTTP 401 / code=40101（不再 42301）",
            resp_expired_wrong.status_code == 401
            and exp_wrong_json.get("code") == 40101
            and exp_wrong_json.get("data") is None,
            f"status={resp_expired_wrong.status_code} body={resp_expired_wrong.text[:500]}",
        )
        rec.check(
            "④ 到期后错误密码时 fail_count 从 0 重新累计为 1，locked_until 清空为 NULL",
            row_after_expired_wrong is not None
            and row_after_expired_wrong["fail_count"] == 1
            and row_after_expired_wrong["locked_until"] is None,
            f"fail_count={row_after_expired_wrong['fail_count'] if row_after_expired_wrong else None} "
            f"locked_until={row_after_expired_wrong['locked_until'] if row_after_expired_wrong else None}",
        )
        resp_expired_ok = client.post(
            "/auth/login", json={"username": LOCKED_USER, "password": LOCKED_PASSWORD}
        )
        exp_ok_json = resp_expired_ok.json() if resp_expired_ok.content else {}
        exp_ok_data = exp_ok_json.get("data") or {}
        rec.note(
            "④ 锁定到期后正确密码请求与响应",
            f"- 响应：HTTP {resp_expired_ok.status_code}\n```json\n{json.dumps(exp_ok_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "④ 到期后正确密码登录 HTTP 200 / code=0 / token 非空",
            resp_expired_ok.status_code == 200
            and exp_ok_json.get("code") == 0
            and isinstance(exp_ok_data.get("token"), str)
            and len(exp_ok_data.get("token") or "") > 0,
            f"status={resp_expired_ok.status_code} body={resp_expired_ok.text[:600]}",
        )
        with conn.cursor() as cur:
            row_exp_ok = _fetch_user(cur, LOCKED_USER)
        rec.check(
            "④ 到期后正确密码登录成功：admin01.fail_count == 0 且 locked_until == NULL",
            row_exp_ok is not None
            and row_exp_ok["fail_count"] == 0
            and row_exp_ok["locked_until"] is None,
            f"fail_count={row_exp_ok['fail_count'] if row_exp_ok else None} "
            f"locked_until={row_exp_ok['locked_until'] if row_exp_ok else None}",
        )

        # ---- ⑤ 连续 4 次失败后第 5 次正确密码：成功并清零 ----
        for i in range(1, 5):
            r = client.post("/auth/login", json={"username": LOCKED_USER, "password": WRONG_PASSWORD})
            with conn.cursor() as cur:
                row_r = _fetch_user(cur, LOCKED_USER)
            rec.check(
                f"⑤ admin01 第 {i} 次错误密码后 fail_count == {i} 且 locked_until 为 NULL",
                r.status_code == 401
                and row_r is not None
                and row_r["fail_count"] == i
                and row_r["locked_until"] is None,
                f"status={r.status_code} fail_count={row_r['fail_count'] if row_r else None} "
                f"locked_until={row_r['locked_until'] if row_r else None}",
            )
        resp_ok = client.post(
            "/auth/login", json={"username": LOCKED_USER, "password": LOCKED_PASSWORD}
        )
        resp_ok_json = resp_ok.json() if resp_ok.content else {}
        data_ok = resp_ok_json.get("data") or {}
        rec.note(
            "⑤ 4 次失败后正确密码登录请求与响应",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps({'username': LOCKED_USER, 'password': LOCKED_PASSWORD}, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp_ok.status_code}\n```json\n{json.dumps(resp_ok_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "⑤ 第 5 次以正确密码登录 HTTP 200 / code=0 / token 非空",
            resp_ok.status_code == 200
            and resp_ok_json.get("code") == 0
            and isinstance(data_ok.get("token"), str)
            and len(data_ok.get("token") or "") > 0,
            f"status={resp_ok.status_code} body={resp_ok.text[:600]}",
        )
        with conn.cursor() as cur:
            row_ok = _fetch_user(cur, LOCKED_USER)
        rec.check(
            "⑤ 登录成功后 admin01.fail_count == 0 且 locked_until == NULL",
            row_ok is not None and row_ok["fail_count"] == 0 and row_ok["locked_until"] is None,
            f"fail_count={row_ok['fail_count'] if row_ok else None} "
            f"locked_until={row_ok['locked_until'] if row_ok else None}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-01-06(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
