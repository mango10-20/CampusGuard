r"""TC-01-05 账号停用（API 部分）：已停用账号以正确/错误密码登录均返回 409/40903，停用判定先于密码校验。

断言来源：openspec/specs/user-auth/spec.md「停用或已删除账号拒绝登录 / 停用账号登录返回 40903」、
openspec/specs/account-management/spec.md「账号启用与停用」、docs/course/测试用例表.md TC-01-05。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-01-05.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-01-05_{RUN_TS}.md"
TEMP_USERNAME = f"tc0105_{RUN_TS}"
TEMP_PASSWORD = "Test@1234"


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
            f"# TC-01-05 执行报告（API） {RUN_TS}",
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


def test_TC_01_05_disabled_account_login():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-01-05.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    temp_id = None
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM user WHERE deleted_at IS NULL")
            users_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM user")
            max_user_before = cur.fetchone()["m"]
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            max_log_before = cur.fetchone()["m"]

        admin_resp = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        admin_json = admin_resp.json() if admin_resp.content else {}
        admin_token = (admin_json.get("data") or {}).get("token") or ""
        rec.note(
            "前置：admin 登录",
            f"- 响应：HTTP {admin_resp.status_code} / code={admin_json.get('code')}\n"
            f"- 非删除 user 数：{users_before}，最大 user.id：{max_user_before}，system_log 总数：{log_count_before}，最大 id：{max_log_before}",
        )
        rec.check(
            "前置：admin 登录成功且基线非删除账号 8 个",
            admin_resp.status_code == 200 and admin_json.get("code") == 0 and len(admin_token) > 0 and users_before == 8,
            f"status={admin_resp.status_code} users_before={users_before}",
        )

        # ---- 创建临时个人账号 ----
        create_body = {
            "username": TEMP_USERNAME,
            "realName": "停用测试",
            "accountType": "personal",
            "staffId": 2,
            "roleIds": [3],
            "password": TEMP_PASSWORD,
        }
        create_resp = client.post(
            "/users", json=create_body, headers={"Authorization": f"Bearer {admin_token}"}
        )
        create_json = create_resp.json() if create_resp.content else {}
        temp_id = (create_json.get("data") or {}).get("id")
        rec.note(
            "前置：创建临时个人账号",
            f"- 请求：`POST {BASE}/users` body=`{json.dumps(create_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {create_resp.status_code}\n```json\n{json.dumps(create_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "前置：创建临时账号 HTTP 200 / code=0 / id 有效",
            create_resp.status_code == 200
            and create_json.get("code") == 0
            and isinstance(temp_id, int)
            and temp_id > max_user_before,
            f"status={create_resp.status_code} body={create_resp.text[:400]}",
        )

        # ---- 停用临时账号 ----
        patch_body = {"status": 0}
        patch_resp = client.patch(
            f"/users/{temp_id}/status",
            json=patch_body,
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        patch_json = patch_resp.json() if patch_resp.content else {}
        patch_data = patch_json.get("data") or {}
        rec.note(
            "前置：停用临时账号",
            f"- 请求：`PATCH {BASE}/users/{temp_id}/status` body=`{json.dumps(patch_body)}`\n"
            f"- 响应：HTTP {patch_resp.status_code}\n```json\n{json.dumps(patch_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "前置：停用 HTTP 200 / code=0 / data.id==临时账号 id / data.status==0",
            patch_resp.status_code == 200
            and patch_json.get("code") == 0
            and patch_data.get("id") == temp_id
            and patch_data.get("status") == 0,
            f"status={patch_resp.status_code} body={patch_resp.text[:400]}",
        )

        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, username, status, deleted_at, fail_count, locked_until FROM user WHERE id=%s",
                (temp_id,),
            )
            disabled_row = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_after_patch = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            max_log_after_patch = cur.fetchone()["m"]
        rec.note(
            "停用后库记录",
            f"- user 行：`{json.dumps(disabled_row, ensure_ascii=False, default=str)}`\n"
            f"- system_log 总数：{log_count_after_patch}，最大 id：{max_log_after_patch}",
        )
        rec.check(
            "停用后库中账号 status==0、deleted_at IS NULL、fail_count==0、locked_until IS NULL",
            disabled_row is not None
            and disabled_row["status"] == 0
            and disabled_row["deleted_at"] is None
            and disabled_row["fail_count"] == 0
            and disabled_row["locked_until"] is None,
            f"row={disabled_row}",
        )

        # ---- ① 正确密码登录：409 / 40903 ----
        login_body = {"username": TEMP_USERNAME, "password": TEMP_PASSWORD}
        resp_correct = client.post("/auth/login", json=login_body)
        json_correct = resp_correct.json() if resp_correct.content else {}
        rec.note(
            "① 已停用账号正确密码登录",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(login_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp_correct.status_code}\n```json\n{json.dumps(json_correct, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "① 正确密码登录 HTTP 409",
            resp_correct.status_code == 409,
            f"status={resp_correct.status_code} body={resp_correct.text[:400]}",
        )
        rec.check(
            "① 响应 code == 40903",
            json_correct.get("code") == 40903,
            f"code={json_correct.get('code')} message={json_correct.get('message')!r}",
        )
        rec.check(
            "① 响应 message == '账号已停用，请联系管理员'",
            json_correct.get("message") == "账号已停用，请联系管理员",
            f"message={json_correct.get('message')!r}",
        )
        rec.check(
            "① 响应 data == null 且响应体不含 token",
            json_correct.get("data") is None and "token" not in resp_correct.text,
            f"data={json_correct.get('data')!r} body={resp_correct.text[:300]}",
        )

        # ---- ② 错误密码登录：仍 409 / 40903（停用优先于密码校验） ----
        wrong_body = {"username": TEMP_USERNAME, "password": "Wrong@12345"}
        resp_wrong = client.post("/auth/login", json=wrong_body)
        json_wrong = resp_wrong.json() if resp_wrong.content else {}
        rec.note(
            "② 已停用账号错误密码登录",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(wrong_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp_wrong.status_code}\n```json\n{json.dumps(json_wrong, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "② 错误密码仍 HTTP 409 / code=40903 / message='账号已停用，请联系管理员' / data=null",
            resp_wrong.status_code == 409
            and json_wrong.get("code") == 40903
            and json_wrong.get("message") == "账号已停用，请联系管理员"
            and json_wrong.get("data") is None,
            f"status={resp_wrong.status_code} body={resp_wrong.text[:400]}",
        )

        # ---- ③ 失败登录后库状态与日志不变 ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT status, fail_count, locked_until FROM user WHERE id=%s",
                (temp_id,),
            )
            after_row = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            max_log_after = cur.fetchone()["m"]
        rec.note(
            "③ 两次失败登录后的库记录",
            f"- user 行：`{json.dumps(after_row, ensure_ascii=False, default=str)}`\n"
            f"- system_log 总数：{log_count_after_patch} -> {log_count_after}，最大 id：{max_log_after_patch} -> {max_log_after}",
        )
        rec.check(
            "③ 失败登录后 status==0、fail_count==0、locked_until IS NULL（未累计失败次数/未锁定）",
            after_row is not None
            and after_row["status"] == 0
            and after_row["fail_count"] == 0
            and after_row["locked_until"] is None,
            f"row={after_row}",
        )
        rec.check(
            "③ 两次失败登录前后 system_log 总数与最大 id 不变",
            log_count_after == log_count_after_patch and max_log_after == max_log_after_patch,
            f"count={log_count_after_patch}->{log_count_after} max={max_log_after_patch}->{max_log_after}",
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
                    log_count_after_cleanup = cur.fetchone()["c"]
                rec.check(
                    "收尾：清理临时账号后 system_log 总数恢复执行前",
                    log_count_after_cleanup == log_count_before,
                    f"before={log_count_before} after={log_count_after_cleanup}",
                )
            except Exception:
                pass
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-01-05(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
