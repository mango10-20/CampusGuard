r"""TC-07-07 重置密码（API）：临时账号连续 5 次错密锁定（423/42301），
admin 重置密码为 Campus@123 后解除锁定、清失败计数、置强制改密标记并写日志。

断言来源：openspec/specs/account-management/spec.md「重置密码与首次改密标记」三个 Scenario、
docs/04-接口契约.md §3、docs/course/测试用例表.md TC-07-07。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-07-07.py -q
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import bcrypt
import httpx
import pymysql

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://127.0.0.1:8000/api/v1"
REPORT_DIR = ROOT / "tests" / "reports"
RUN_TS = datetime.now().strftime("%Y%m%d_%H%M%S")
REPORT_PATH = REPORT_DIR / f"run_TC-07-07_{RUN_TS}.md"
TEMP_USERNAME = f"tc0707_{RUN_TS}"
INIT_PASSWORD = "Init@1234"
RESET_PASSWORD = "Campus@123"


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
            f"# TC-07-07 执行报告（API） {RUN_TS}",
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


def _is_iso_with_tz(value):
    if not isinstance(value, str) or not value:
        return False
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return dt.tzinfo is not None and dt.utcoffset() is not None


def test_TC_07_07_reset_password_unlock():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-07-07.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    temp_id = None
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM user WHERE deleted_at IS NULL")
            users_before = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_base = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_base = cur.fetchone()["m"]

        admin_resp = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        admin_json = admin_resp.json() if admin_resp.content else {}
        admin_token = (admin_json.get("data") or {}).get("token") or ""
        rec.note(
            "前置：admin 登录与基线计数",
            f"- admin 登录 HTTP {admin_resp.status_code} / code={admin_json.get('code')} / token 非空={bool(admin_token)}\n"
            f"- 非删除 user 数：{users_before}，system_log 总数/最大 id：{log_count_base}/{log_max_base}",
        )
        rec.check(
            "前置：admin 登录成功，baseline 非删除账号 8 个",
            admin_resp.status_code == 200
            and admin_json.get("code") == 0
            and len(admin_token) > 0
            and users_before == 8,
            f"status={admin_resp.status_code} users_before={users_before}",
        )
        headers = {"Authorization": f"Bearer {admin_token}"}

        # ---- 创建临时个人账号 ----
        create_body = {
            "username": TEMP_USERNAME,
            "realName": "重置密码测试",
            "accountType": "personal",
            "staffId": 2,
            "roleIds": [3],
            "password": INIT_PASSWORD,
        }
        create_resp = client.post("/users", json=create_body, headers=headers)
        create_json = create_resp.json() if create_resp.content else {}
        create_data = create_json.get("data") or {}
        temp_id = create_data.get("id")
        rec.note(
            "前置：创建临时个人账号",
            f"- 请求 body：`{json.dumps(create_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {create_resp.status_code} / code={create_json.get('code')} / data.id={temp_id}",
        )
        rec.check(
            "前置：创建临时个人账号成功（HTTP 200 / code=0 / id 为正整数）",
            create_resp.status_code == 200
            and create_json.get("code") == 0
            and isinstance(temp_id, int),
            f"status={create_resp.status_code} body={create_resp.text[:300]}",
        )

        # ---- 连续 5 次错误密码 ----
        attempts = []
        for i in range(1, 6):
            r = client.post("/auth/login", json={"username": TEMP_USERNAME, "password": "Wrong@12345"})
            j = r.json() if r.content else {}
            attempts.append((i, r.status_code, j))
        rec.note(
            "① 连续 5 次错误密码登录",
            "\n".join(
                f"- 第 {i} 次：HTTP {st} / code={j.get('code')} / message={j.get('message')} / data={j.get('data')}"
                for i, st, j in attempts
            ),
        )
        locked_until = attempts[4][2].get("data", {}).get("lockedUntil") if isinstance(attempts[4][2].get("data"), dict) else None
        rec.check(
            "① 前 4 次错误密码均 HTTP 401 / code=40101；第 5 次 HTTP 423 / code=42301 / data.lockedUntil 为带时区 ISO 时间",
            all(st == 401 and j.get("code") == 40101 for _, st, j in attempts[:4])
            and attempts[4][1] == 423
            and attempts[4][2].get("code") == 42301
            and isinstance(attempts[4][2].get("data"), dict)
            and _is_iso_with_tz(locked_until),
            f"attempts={[(i, st, j.get('code'), j.get('data')) for i, st, j in attempts]}",
        )

        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, status, must_change_pwd, fail_count, locked_until, deleted_at, password_hash "
                "FROM user WHERE id=%s",
                (temp_id,),
            )
            row_locked = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_before_reset = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_before_reset = cur.fetchone()["m"]
        rec.note(
            "① 锁定后数据库状态",
            f"- `{json.dumps({k: v for k, v in row_locked.items() if k != 'password_hash'}, ensure_ascii=False, default=str)}`\n"
            f"- password_hash 前缀：`{row_locked['password_hash'][:7]}`\n"
            f"- 重置前 system_log 总数/最大 id：{log_count_before_reset}/{log_max_before_reset}",
        )
        rec.check(
            "① DB：临时账号 fail_count=5、locked_until 非空",
            row_locked is not None
            and row_locked["fail_count"] == 5
            and row_locked["locked_until"] is not None,
            f"row={row_locked}",
        )
        hash_before = row_locked["password_hash"]

        # ---- admin 重置密码 ----
        reset_resp = client.post(f"/users/{temp_id}/reset-password", headers=headers)
        reset_json = reset_resp.json() if reset_resp.content else {}
        reset_data = reset_json.get("data") or {}
        rec.note(
            "② POST /api/v1/users/{id}/reset-password（不传请求体）",
            f"- 响应：HTTP {reset_resp.status_code}\n```json\n{json.dumps(reset_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "② 重置响应：HTTP 200 / code=0 / message='ok' / data 恰 4 键且值正确",
            reset_resp.status_code == 200
            and reset_json.get("code") == 0
            and reset_json.get("message") == "ok"
            and isinstance(reset_json.get("data"), dict)
            and set(reset_data.keys()) == {"userId", "username", "password", "mustChangePwd"}
            and reset_data.get("userId") == temp_id
            and reset_data.get("username") == TEMP_USERNAME
            and reset_data.get("password") == RESET_PASSWORD
            and reset_data.get("mustChangePwd") is True,
            f"status={reset_resp.status_code} data={reset_data} body={reset_resp.text[:400]}",
        )

        # ---- 旧密码登录 ----
        old_resp = client.post("/auth/login", json={"username": TEMP_USERNAME, "password": INIT_PASSWORD})
        old_json = old_resp.json() if old_resp.content else {}
        rec.note(
            "③ 用旧密码 Init@1234 登录",
            f"- 响应：HTTP {old_resp.status_code} / code={old_json.get('code')} / message={old_json.get('message')} / data={old_json.get('data')}",
        )
        rec.check(
            "③ 旧密码登录：HTTP 401 / code=40101 / data=null",
            old_resp.status_code == 401 and old_json.get("code") == 40101 and old_json.get("data") is None,
            f"status={old_resp.status_code} body={old_resp.text[:300]}",
        )

        # ---- 新密码登录 ----
        new_resp = client.post("/auth/login", json={"username": TEMP_USERNAME, "password": RESET_PASSWORD})
        new_json = new_resp.json() if new_resp.content else {}
        new_data = new_json.get("data") or {}
        new_user = new_data.get("user") or {}
        rec.note(
            "③ 用重置后的密码 Campus@123 登录",
            f"- 响应：HTTP {new_resp.status_code}\n```json\n{json.dumps(new_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "③ 重置密码登录：HTTP 200 / code=0 / token 非空 / username 正确 / mustChangePwd=true / roles=['viewer']",
            new_resp.status_code == 200
            and new_json.get("code") == 0
            and isinstance(new_data.get("token"), str)
            and len(new_data.get("token")) > 0
            and new_user.get("username") == TEMP_USERNAME
            and new_user.get("mustChangePwd") is True
            and new_user.get("roles") == ["viewer"],
            f"status={new_resp.status_code} body={new_resp.text[:400]}",
        )

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, status, must_change_pwd, fail_count, locked_until, deleted_at, password_hash "
                "FROM user WHERE id=%s",
                (temp_id,),
            )
            row_after = cur.fetchone()
            cur.execute(
                "SELECT id, user_id, module, action, target_type, target_id, success, detail "
                "FROM system_log WHERE module='account' AND action='user.reset_password' "
                "AND target_id=%s ORDER BY id DESC LIMIT 1",
                (str(temp_id),),
            )
            log_row = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_after = cur.fetchone()["m"]
        detail_parsed = None
        try:
            detail_parsed = json.loads(log_row["detail"]) if log_row and log_row["detail"] else None
        except Exception:
            detail_parsed = log_row["detail"] if log_row else None
        bcrypt_new = bcrypt.checkpw(RESET_PASSWORD.encode("utf-8"), row_after["password_hash"].encode("utf-8"))
        bcrypt_old = bcrypt.checkpw(INIT_PASSWORD.encode("utf-8"), row_after["password_hash"].encode("utf-8"))
        rec.note(
            "② 重置后数据库与日志",
            f"- user 行：`{json.dumps({k: v for k, v in row_after.items() if k != 'password_hash'}, ensure_ascii=False, default=str)}`\n"
            f"- password_hash 前缀=`{row_after['password_hash'][:7]}`，与重置前不同={row_after['password_hash'] != hash_before}，"
            f"bcrypt(Campus@123)={bcrypt_new}，bcrypt(Init@1234)={bcrypt_old}\n"
            f"- user.reset_password 日志：`{json.dumps(log_row, ensure_ascii=False, default=str)}`（detail 解析={detail_parsed}）\n"
            f"- 重置前 system_log 总数/最大 id：{log_count_before_reset}/{log_max_before_reset} -> 重置后 {log_count_after}/{log_max_after}",
        )
        rec.check(
            "DB：重置后 must_change_pwd=1、fail_count=0、locked_until IS NULL、deleted_at IS NULL、status=1",
            row_after is not None
            and row_after["must_change_pwd"] == 1
            and row_after["fail_count"] == 0
            and row_after["locked_until"] is None
            and row_after["deleted_at"] is None
            and row_after["status"] == 1,
            f"row_after={row_after}",
        )
        rec.check(
            "DB：password_hash 与重置前不同、以 $2b$ 开头，bcrypt(Campus@123) 为真、bcrypt(Init@1234) 为假",
            row_after["password_hash"] != hash_before
            and row_after["password_hash"].startswith("$2b$")
            and bcrypt_new
            and not bcrypt_old,
            f"prefix={row_after['password_hash'][:7]} changed={row_after['password_hash'] != hash_before} new={bcrypt_new} old={bcrypt_old}",
        )
        rec.check(
            "DB：system_log 新增 1 行 module='account' / action='user.reset_password' / user_id=1 / target_type='user' / target_id=str(临时id) / success=1",
            log_count_after == log_count_before_reset + 1
            and log_max_after > log_max_before_reset
            and log_row is not None
            and log_row["id"] > log_max_before_reset
            and log_row["module"] == "account"
            and log_row["action"] == "user.reset_password"
            and log_row["user_id"] == 1
            and log_row["target_type"] == "user"
            and log_row["target_id"] == str(temp_id)
            and log_row["success"] == 1,
            f"count={log_count_before_reset}->{log_count_after} max={log_max_before_reset}->{log_max_after} log={log_row}",
        )
        log_text = json.dumps(log_row, ensure_ascii=False, default=str)
        rec.check(
            "DB：日志 detail 解析含 username 与 mustChangePwd=true；detail 与响应 message 全文均不含明文 Campus@123",
            isinstance(detail_parsed, dict)
            and detail_parsed.get("username") == TEMP_USERNAME
            and detail_parsed.get("mustChangePwd") is True
            and RESET_PASSWORD not in (log_row["detail"] if log_row and log_row["detail"] else "")
            and RESET_PASSWORD not in log_text
            and RESET_PASSWORD not in (reset_json.get("message") or ""),
            f"detail={detail_parsed} log_text_has_pwd={RESET_PASSWORD in log_text} message={reset_json.get('message')}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            try:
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
                    cur.execute("SELECT COUNT(*) AS c FROM system_log")
                    log_count_cleanup = cur.fetchone()["c"]
                    cur.execute("SELECT COUNT(*) AS c FROM user WHERE deleted_at IS NULL")
                    users_cleanup = cur.fetchone()["c"]
                rec.check(
                    "收尾：清理临时账号后 system_log 总数与非删除账号数恢复执行前",
                    log_count_cleanup == log_count_base and users_cleanup == users_before,
                    f"log={log_count_base}->{log_count_cleanup} users={users_before}->{users_cleanup}",
                )
            except Exception:
                pass
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-07-07(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
