r"""TC-01-02 岗位账号登录（API 部分）：post-lab 登录返回 needSelectStaff=true、staffId=null、areaId=2 与 guard 权限点。

断言来源：openspec/specs/user-auth/spec.md「岗位账号登录的选人开关」两个 Scenario（needSelectStaff 为 true、
附带 staffId 不改变返回值）与「账号密码登录」「JWT 请求鉴权」、docs/04 §1 登录端点、
docs/05 §5 岗位账号规则、docs/course/测试用例表.md TC-01-02（「弹人员选择框」与 spec 冲突，以 spec 为准）。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-01-02.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-01-02_{RUN_TS}.md"

USER_KEYS = [
    "id", "username", "realName", "accountType", "areaId", "staffId",
    "needSelectStaff", "dept", "roles", "permissions", "mustChangePwd",
]
GUARD_PERMISSIONS = [
    "camera:view", "event:view", "event:review",
    "task:view", "task:handle", "stat:view",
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
            f"# TC-01-02 执行报告（API） {RUN_TS}",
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


def test_TC_01_02_post_login():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-01-02.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, username, real_name, account_type, area_id, staff_id, status, "
                "fail_count, locked_until, deleted_at, must_change_pwd FROM user WHERE username='post-lab'"
            )
            post_row = cur.fetchone()
            cur.execute(
                "SELECT r.code, r.permissions FROM user_role ur JOIN role r ON r.id = ur.role_id "
                "WHERE ur.user_id = %s",
                (post_row["id"] if post_row else 3,),
            )
            role_rows = cur.fetchall()
            cur.execute("SELECT id, code, name, enabled FROM area WHERE id=2")
            area_row = cur.fetchone()

        db_roles = sorted([r["code"] for r in role_rows])
        db_perms = set()
        for r in role_rows:
            if r["code"] == "guard":
                db_perms = set(json.loads(r["permissions"]))
        rec.note(
            "前置：post-lab 账号、角色与区域基线",
            "- user(post-lab)：`" + json.dumps(post_row, ensure_ascii=False, default=str) + "`\n"
            f"- 绑定角色：`{db_roles}`；role(guard).permissions（{len(db_perms)} 项）：`{json.dumps(sorted(db_perms), ensure_ascii=False)}`\n"
            "- area(2)：`" + json.dumps(area_row, ensure_ascii=False, default=str) + "`",
        )
        rec.check(
            "前置：post-lab 为启用岗位账号，area_id=2，staff_id=NULL，未锁定且未删除",
            post_row is not None
            and post_row["id"] == 3
            and post_row["account_type"] == "post"
            and post_row["area_id"] == 2
            and post_row["staff_id"] is None
            and post_row["real_name"] == "实验楼保安亭"
            and post_row["status"] == 1
            and (post_row["fail_count"] or 0) == 0
            and post_row["locked_until"] is None
            and post_row["deleted_at"] is None,
            f"post_row={post_row}",
        )
        rec.check(
            "前置：post-lab 绑定 guard 角色，权限点为 6 项且与预期集合一致",
            "guard" in db_roles and len(db_perms) == 6 and db_perms == set(GUARD_PERMISSIONS),
            f"roles={db_roles} db_perms={sorted(db_perms)}",
        )
        rec.check(
            "前置：区域 2 名称为实验楼且启用",
            area_row is not None and area_row["name"] == "实验楼" and area_row["enabled"] == 1,
            f"area_row={area_row}",
        )

        # ---- 正常登录 ----
        login_body = {"username": "post-lab", "password": "Post@123"}
        resp = client.post("/auth/login", json=login_body)
        resp_json = resp.json() if resp.content else {}
        data = resp_json.get("data") if isinstance(resp_json.get("data"), dict) else {}
        user = data.get("user") if isinstance(data.get("user"), dict) else {}
        token = data.get("token")

        rec.note(
            "登录请求与响应（正常）",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(login_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp.status_code}\n```json\n{json.dumps(resp_json, ensure_ascii=False, indent=2)}\n```",
        )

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

        rec.check(
            "data.user 含 11 个约定字段",
            all(k in user for k in USER_KEYS),
            f"missing={[k for k in USER_KEYS if k not in user]} keys={sorted(user.keys())}",
        )
        rec.check("user.id == 3", user.get("id") == 3, f"id={user.get('id')!r}")
        rec.check("user.username == post-lab", user.get("username") == "post-lab",
                  f"username={user.get('username')!r}")
        rec.check("user.realName == 实验楼保安亭", user.get("realName") == "实验楼保安亭",
                  f"realName={user.get('realName')!r}")
        rec.check("user.accountType == post", user.get("accountType") == "post",
                  f"accountType={user.get('accountType')!r}")
        rec.check("user.needSelectStaff == true", user.get("needSelectStaff") is True,
                  f"needSelectStaff={user.get('needSelectStaff')!r}")
        rec.check("user.staffId == null", user.get("staffId") is None,
                  f"staffId={user.get('staffId')!r}")
        rec.check("user.areaId == 2", user.get("areaId") == 2,
                  f"areaId={user.get('areaId')!r}")
        roles = user.get("roles") or []
        rec.check("user.roles 含 guard",
                  isinstance(roles, list) and "guard" in roles,
                  f"roles={roles!r}")
        api_perms = user.get("permissions") or []
        rec.check(
            "user.permissions 与 role.guard 权限点完全一致（6 项）",
            isinstance(api_perms, list) and len(api_perms) == 6 and set(api_perms) == db_perms,
            f"api_perms={sorted(api_perms) if isinstance(api_perms, list) else api_perms} "
            f"db_perms={sorted(db_perms)}",
        )
        rec.check(
            "user.mustChangePwd == false（与库中 must_change_pwd=0 一致）",
            user.get("mustChangePwd") is False and post_row["must_change_pwd"] == 0,
            f"api={user.get('mustChangePwd')!r} db={post_row['must_change_pwd']}",
        )

        # ---- 附带 staffId 再登录，返回值不变 ----
        with_staff_body = {"username": "post-lab", "password": "Post@123", "staffId": 2}
        resp2 = client.post("/auth/login", json=with_staff_body)
        resp2_json = resp2.json() if resp2.content else {}
        user2 = _get(resp2_json, "data", "user", default={}) or {}
        rec.note(
            "登录请求与响应（附带 staffId）",
            f"- 请求：`POST {BASE}/auth/login` body=`{json.dumps(with_staff_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {resp2.status_code} code={resp2_json.get('code')} "
            f"user.staffId={user2.get('staffId')!r} user.needSelectStaff={user2.get('needSelectStaff')!r}",
        )
        rec.check("附带 staffId 登录返回 HTTP 200 且 code == 0",
                  resp2.status_code == 200 and resp2_json.get("code") == 0,
                  f"status={resp2.status_code} code={resp2_json.get('code')}")
        rec.check("附带 staffId 后 user.staffId 仍为 null",
                  user2.get("staffId") is None,
                  f"staffId={user2.get('staffId')!r}")
        rec.check("附带 staffId 后 user.needSelectStaff 仍为 true",
                  user2.get("needSelectStaff") is True,
                  f"needSelectStaff={user2.get('needSelectStaff')!r}")

        # ---- token 可用性 ----
        me_resp = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
        me_json = me_resp.json() if me_resp.content else {}
        me_user = _get(me_json, "data", "user", default={}) or {}
        rec.note(
            "GET /auth/me 验证 token",
            f"- 请求：`GET {BASE}/auth/me` headers=`Authorization: Bearer <post-lab token>`\n"
            f"- 响应：HTTP {me_resp.status_code} code={me_json.get('code')} "
            f"user=`{json.dumps(me_user, ensure_ascii=False)}`",
        )
        rec.check("带 token 请求 /auth/me 返回 HTTP 200 且 code == 0",
                  me_resp.status_code == 200 and me_json.get("code") == 0,
                  f"status={me_resp.status_code} code={me_json.get('code')}")
        rec.check("auth/me 返回 user.username == post-lab 且 accountType == post",
                  me_user.get("username") == "post-lab" and me_user.get("accountType") == "post",
                  f"username={me_user.get('username')!r} accountType={me_user.get('accountType')!r}")
        rec.check("auth/me 返回 needSelectStaff == true 且 staffId == null",
                  me_user.get("needSelectStaff") is True and me_user.get("staffId") is None,
                  f"needSelectStaff={me_user.get('needSelectStaff')!r} staffId={me_user.get('staffId')!r}")
        rec.check("auth/me 返回 areaId == 2",
                  me_user.get("areaId") == 2,
                  f"areaId={me_user.get('areaId')!r}")
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-01-02(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
