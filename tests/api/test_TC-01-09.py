r"""TC-01-09 篡改或过期令牌（API 部分）：伪造/篡改/不存在用户 token 返回 401/40101，过期 token 返回 401/40102。

断言来源：openspec/specs/user-auth/spec.md「JWT 请求鉴权」各 Scenario、
docs/04-接口契约.md §2、docs/course/测试用例表.md TC-01-09（过期码以 spec 的 40102 为准）。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-01-09.py -q
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx
import jwt
import pymysql

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://127.0.0.1:8000/api/v1"
REPORT_DIR = ROOT / "tests" / "reports"
RUN_TS = datetime.now().strftime("%Y%m%d_%H%M%S")
REPORT_PATH = REPORT_DIR / f"run_TC-01-09_{RUN_TS}.md"
UNAUTHORIZED_MSG = "未登录或登录已失效"
EXPIRED_MSG = "登录已过期，请重新登录"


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


def _jwt_settings():
    env_file = ROOT / "server" / ".env"
    secret = "dev-secret-change-me"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("JWT_SECRET="):
                secret = line.split("=", 1)[1].strip() or secret
                break
    return secret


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
            f"# TC-01-09 执行报告（API） {RUN_TS}",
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


def test_TC_01_09_tampered_or_expired_token():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-01-09.py -q"
    client = httpx.Client(base_url=BASE, timeout=15.0)
    conn = None
    try:
        secret = _jwt_settings()
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_before = cur.fetchone()["m"]
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM user")
            user_before = cur.fetchone()
            cur.execute("SELECT status, deleted_at FROM user WHERE id=1")
            admin_row_before = cur.fetchone()

        login_resp = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        login_json = login_resp.json() if login_resp.content else {}
        valid_token = (login_json.get("data") or {}).get("token") or ""
        rec.note(
            "前置：admin 登录与基线计数",
            f"- 登录：HTTP {login_resp.status_code} / code={login_json.get('code')} / token 非空={bool(valid_token)}\n"
            f"- JWT_SECRET 来源：`server/.env`（{'已读取' if secret != 'dev-secret-change-me' else '缺省 dev-secret-change-me'}）\n"
            f"- system_log 总数：{log_count_before}，最大 id：{log_max_before}\n"
            f"- user 总数：{user_before['c']}，最大 id：{user_before['m']}，admin 行：{json.dumps(admin_row_before, ensure_ascii=False, default=str)}",
        )
        rec.check(
            "前置：admin 登录成功并取得有效 token",
            login_resp.status_code == 200 and login_json.get("code") == 0 and len(valid_token) > 0,
            f"status={login_resp.status_code} body={login_resp.text[:300]}",
        )

        # ---- 构造非法 token ----
        now = datetime.now(timezone.utc)
        wrong_secret_token = jwt.encode(
            {"sub": "1", "iat": now, "exp": now + timedelta(hours=1)},
            "wrong-secret-tc0109-0123456789abcdef-0123456789",
            algorithm="HS256",
        )
        parts = valid_token.split(".")
        tampered_last = ("A" if parts[-1][-1] != "A" else "B")
        tampered_token = ".".join(parts[:-1] + [parts[-1][:-1] + tampered_last])
        ghost_user_token = jwt.encode(
            {"sub": "999999", "iat": now, "exp": now + timedelta(hours=1)},
            secret,
            algorithm="HS256",
        )
        expired_token = jwt.encode(
            {"sub": "1", "iat": now - timedelta(hours=2), "exp": now - timedelta(minutes=1)},
            secret,
            algorithm="HS256",
        )

        variants = [
            ("① 无 Authorization 头", {}, 40101, UNAUTHORIZED_MSG),
            ("② Bearer invalid.token.value", {"Authorization": "Bearer invalid.token.value"}, 40101, UNAUTHORIZED_MSG),
            ("③ Bearer 无令牌值", {"Authorization": "Bearer"}, 40101, UNAUTHORIZED_MSG),
            ("④ 非 Bearer 前缀 Token <有效 token>", {"Authorization": f"Token {valid_token}"}, 40101, UNAUTHORIZED_MSG),
            ("⑤ 错误密钥签发的 token", {"Authorization": f"Bearer {wrong_secret_token}"}, 40101, UNAUTHORIZED_MSG),
            ("⑥ 篡改签名的有效 token", {"Authorization": f"Bearer {tampered_token}"}, 40101, UNAUTHORIZED_MSG),
            ("⑦ 正确密钥但 sub=999999 的 token", {"Authorization": f"Bearer {ghost_user_token}"}, 40101, UNAUTHORIZED_MSG),
            ("⑧ 已过期 60 秒的 token", {"Authorization": f"Bearer {expired_token}"}, 40102, EXPIRED_MSG),
        ]

        for label, headers, expected_code, expected_msg in variants:
            resp = client.get("/auth/me", headers=headers)
            body = resp.json() if resp.content else {}
            rec.note(
                f"{label} 请求 GET /auth/me",
                f"- 响应：HTTP {resp.status_code}\n```json\n{json.dumps(body, ensure_ascii=False, indent=2)}\n```",
            )
            rec.check(
                f"{label}：HTTP 401 / code={expected_code} / message='{expected_msg}' / data=null",
                resp.status_code == 401
                and body.get("code") == expected_code
                and body.get("message") == expected_msg
                and body.get("data") is None,
                f"status={resp.status_code} body={resp.text[:400]}",
            )

        # ---- 抽验 GET /events ----
        event_cases = [
            ("②", {"Authorization": "Bearer invalid.token.value"}, 40101, UNAUTHORIZED_MSG),
            ("⑤", {"Authorization": f"Bearer {wrong_secret_token}"}, 40101, UNAUTHORIZED_MSG),
            ("⑥", {"Authorization": f"Bearer {tampered_token}"}, 40101, UNAUTHORIZED_MSG),
            ("⑧", {"Authorization": f"Bearer {expired_token}"}, 40102, EXPIRED_MSG),
        ]
        for tag, headers, expected_code, expected_msg in event_cases:
            resp = client.get("/events", headers=headers)
            body = resp.json() if resp.content else {}
            rec.note(
                f"{tag} 变体请求 GET /events",
                f"- 响应：HTTP {resp.status_code}\n```json\n{json.dumps(body, ensure_ascii=False, indent=2)}\n```",
            )
            rec.check(
                f"{tag} 变体 GET /events：HTTP 401 / code={expected_code} / message='{expected_msg}' / data=null",
                resp.status_code == 401
                and body.get("code") == expected_code
                and body.get("message") == expected_msg
                and body.get("data") is None,
                f"status={resp.status_code} body={resp.text[:400]}",
            )

        # ---- 有效 token 正常访问 ----
        me_resp = client.get("/auth/me", headers={"Authorization": f"Bearer {valid_token}"})
        me_json = me_resp.json() if me_resp.content else {}
        rec.note(
            "有效 admin token 请求 GET /auth/me",
            f"- 响应：HTTP {me_resp.status_code}\n```json\n{json.dumps(me_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "有效 admin token GET /auth/me：HTTP 200 / code=0 / data.user.username='admin'",
            me_resp.status_code == 200
            and me_json.get("code") == 0
            and (me_json.get("data") or {}).get("user", {}).get("username") == "admin",
            f"status={me_resp.status_code} body={me_resp.text[:300]}",
        )

        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_after = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_after = cur.fetchone()["m"]
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM user")
            user_after = cur.fetchone()
            cur.execute("SELECT status, deleted_at FROM user WHERE id=1")
            admin_row_after = cur.fetchone()
        rec.note(
            "请求后的数据库计数",
            f"- system_log：{log_count_before}/{log_max_before} -> {log_count_after}/{log_max_after}\n"
            f"- user：{user_before} -> {user_after}\n"
            f"- admin 行：{json.dumps(admin_row_after, ensure_ascii=False, default=str)}",
        )
        rec.check(
            "全部请求前后 system_log 总数与最大 id 不变",
            log_count_after == log_count_before and log_max_after == log_max_before,
            f"before=({log_count_before},{log_max_before}) after=({log_count_after},{log_max_after})",
        )
        rec.check(
            "全部请求前后 user 总数/最大 id 不变、admin.status==1 且 deleted_at IS NULL",
            user_after == user_before
            and admin_row_after is not None
            and admin_row_after["status"] == 1
            and admin_row_after["deleted_at"] is None,
            f"user=({user_before}->{user_after}) admin={admin_row_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-01-09(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
