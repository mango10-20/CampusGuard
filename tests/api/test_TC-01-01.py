r"""TC-01-01 管理员正常登录（API 部分）：admin 登录返回 token、expiresIn、权限点与 user 字段。

断言来源：openspec/specs/user-auth/spec.md「账号密码登录 / 个人账号密码正确登录成功」、
docs/04 §1 登录端点、docs/08 账号清单、docs/course/测试用例表.md TC-01-01。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-01-01.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-01-01_{RUN_TS}.md"

USER_KEYS = [
    "id", "username", "realName", "accountType", "areaId", "staffId",
    "needSelectStaff", "dept", "roles", "permissions", "mustChangePwd",
]
ADMIN_PERMISSIONS = [
    "account:view", "account:manage", "camera:view", "camera:manage",
    "rule:view", "rule:manage", "event:view", "event:review",
    "task:view", "task:dispatch", "task:handle", "task:recheck",
    "stat:view", "stat:export", "log:view",
]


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
            f"# TC-01-01 执行报告（API） {RUN_TS}",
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


def test_TC_01_01_admin_login():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-01-01.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, username, status, must_change_pwd, staff_id, fail_count, "
                "locked_until, deleted_at FROM user WHERE username='admin'"
            )
            admin_row = cur.fetchone()
            cur.execute("SELECT permissions FROM role WHERE code='admin'")
            role_row = cur.fetchone()

        db_perms = set(json.loads(role_row["permissions"])) if role_row else set()
        rec.note(
            "前置：admin 账号与角色权限基线",
            f"- user(admin)：`{json.dumps(admin_row, ensure_ascii=False, default=str)}`\n"
            f"- role(admin).permissions（{len(db_perms)} 项）：`{json.dumps(sorted(db_perms), ensure_ascii=False)}`",
        )
        rec.check(
            "前置：admin 账号启用未锁定且未绑定自然人（staff_id=NULL）",
            admin_row is not None
            and admin_row["id"] == 1
            and admin_row["status"] == 1
            and admin_row["staff_id"] is None
            and (admin_row["fail_count"] or 0) == 0
            and admin_row["locked_until"] is None
            and admin_row["deleted_at"] is None,
            f"admin_row={admin_row}",
        )
        rec.check(
            "前置：角色 admin 权限点为 15 项且与预期集合一致",
            len(db_perms) == 15 and db_perms == set(ADMIN_PERMISSIONS),
            f"db_perms={sorted(db_perms)}",
        )

        # ---- 登录 ----
        login_body = {"username": "admin", "password": "Admin@123"}
        resp = client.post("/auth/login", json=login_body)
        resp_json = resp.json() if resp.content else {}
        data = resp_json.get("data") if isinstance(resp_json.get("data"), dict) else {}
        user = data.get("user") if isinstance(data.get("user"), dict) else {}
        token = data.get("token")

        rec.note(
            "登录请求与响应",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(login_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp.status_code}\n```json\n{json.dumps(resp_json, ensure_ascii=False, indent=2)}\n```",
        )

        # ---- HTTP / 包裹断言 ----
        rec.check("HTTP 200", resp.status_code == 200,
                  f"status={resp.status_code} body={resp.text[:800]}")
        rec.check("code == 0", resp_json.get("code") == 0,
                  f"code={resp_json.get('code')} message={resp_json.get('message')}")
        rec.check("message == ok", resp_json.get("message") == "ok",
                  f"message={resp_json.get('message')!r}")
        rec.check("data.token 为非空字符串",
                  isinstance(token, str) and len(token.strip()) > 0,
                  f"token={str(token)[:40]!r}")
        rec.check("data.expiresIn == 28800", data.get("expiresIn") == 28800,
                  f"expiresIn={data.get('expiresIn')!r}")

        # ---- user 字段断言 ----
        rec.check(
            "data.user 含 11 个约定字段",
            all(k in user for k in USER_KEYS),
            f"missing={[k for k in USER_KEYS if k not in user]} keys={sorted(user.keys())}",
        )
        rec.check("user.id == 1", user.get("id") == 1, f"id={user.get('id')!r}")
        rec.check("user.username == admin", user.get("username") == "admin",
                  f"username={user.get('username')!r}")
        rec.check("user.realName == 张伟", user.get("realName") == "张伟",
                  f"realName={user.get('realName')!r}")
        rec.check("user.accountType == personal", user.get("accountType") == "personal",
                  f"accountType={user.get('accountType')!r}")
        rec.check("user.needSelectStaff == false", user.get("needSelectStaff") is False,
                  f"needSelectStaff={user.get('needSelectStaff')!r}")
        rec.check("user.areaId == null", user.get("areaId") is None,
                  f"areaId={user.get('areaId')!r}")
        rec.check("user.staffId == null", user.get("staffId") is None,
                  f"staffId={user.get('staffId')!r}")
        roles = user.get("roles") or []
        rec.check("user.roles 含 admin", isinstance(roles, list) and "admin" in roles,
                  f"roles={roles!r}")
        api_perms = user.get("permissions") or []
        rec.check(
            "user.permissions 与 role.admin 权限点完全一致（15 项）",
            isinstance(api_perms, list) and len(api_perms) == 15 and set(api_perms) == db_perms,
            f"api_perms={sorted(api_perms) if isinstance(api_perms, list) else api_perms} "
            f"db_perms={sorted(db_perms)}",
        )
        expected_must_change = bool(admin_row["must_change_pwd"]) if admin_row else False
        rec.check(
            "user.mustChangePwd 与库中 must_change_pwd 一致（false）",
            user.get("mustChangePwd") is expected_must_change and user.get("mustChangePwd") is False,
            f"api={user.get('mustChangePwd')!r} db={admin_row['must_change_pwd'] if admin_row else None}",
        )

        # ---- token 可用性 ----
        me_resp = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
        me_json = me_resp.json() if me_resp.content else {}
        rec.note(
            "GET /auth/me 验证 token",
            f"- 请求：`GET {BASE}/auth/me` headers=`Authorization: Bearer <admin token>`\n"
            f"- 响应：HTTP {me_resp.status_code} code={me_json.get('code')} "
            f"user.username={_get(me_json, 'data', 'user', 'username')!r}",
        )
        rec.check("带 token 请求 /auth/me 返回 HTTP 200 且 code == 0",
                  me_resp.status_code == 200 and me_json.get("code") == 0,
                  f"status={me_resp.status_code} code={me_json.get('code')}")
        rec.check("auth/me 返回 user.username == admin",
                  _get(me_json, "data", "user", "username") == "admin",
                  f"data.user.username={_get(me_json, 'data', 'user', 'username')!r}")
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-01-01(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
