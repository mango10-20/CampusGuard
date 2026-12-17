r"""TC-10-01 新增/修改人员（API）：admin 新增人员（常驻区域 2）返回 200，
PUT 修改姓名/电话/区域后在职状态不变，写 staff.create/staff.update 日志。

断言来源：openspec/specs/account-management/spec.md「人员新增与修改 / 新增与修改人员」、
docs/04-接口契约.md §3、docs/course/测试用例表.md TC-10-01。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-10-01.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-10-01_{RUN_TS}.md"
TEMP_NAME = f"测试安保TC1001_{RUN_TS}"
TEMP_NAME_NEW = f"测试安保TC1001改_{RUN_TS}"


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
            f"# TC-10-01 执行报告（API） {RUN_TS}",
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


def test_TC_10_01_staff_create_update():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-10-01.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    new_id = None
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM staff")
            staff_count_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM staff")
            max_staff_before = cur.fetchone()["m"]
            cur.execute("SELECT COUNT(*) AS c FROM system_log")
            log_count_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_before = cur.fetchone()["m"]

        admin_resp = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        admin_json = admin_resp.json() if admin_resp.content else {}
        admin_token = (admin_json.get("data") or {}).get("token") or ""
        headers = {"Authorization": f"Bearer {admin_token}"}
        rec.note(
            "前置：admin 登录与基线计数",
            f"- admin 登录 HTTP {admin_resp.status_code} / code={admin_json.get('code')} / token 非空={bool(admin_token)}\n"
            f"- staff 总数/最大 id：{staff_count_before}/{max_staff_before}；system_log 总数/最大 id：{log_count_before}/{log_max_before}",
        )
        rec.check(
            "前置：admin 登录成功，baseline staff 9 人且最大 id=14",
            admin_resp.status_code == 200
            and admin_json.get("code") == 0
            and len(admin_token) > 0
            and staff_count_before == 9
            and max_staff_before == 14,
            f"status={admin_resp.status_code} staff={staff_count_before} max={max_staff_before}",
        )

        # ---- ① 新增人员 ----
        create_body = {"name": TEMP_NAME, "phone": "13700000009", "areaId": 2}
        create_resp = client.post("/staff", json=create_body, headers=headers)
        create_json = create_resp.json() if create_resp.content else {}
        create_data = create_json.get("data") or {}
        new_id = create_data.get("id")
        rec.note(
            "① POST /api/v1/staff 新增人员",
            f"- 请求 body：`{json.dumps(create_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {create_resp.status_code}\n```json\n{json.dumps(create_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "① 新增人员：HTTP 200 / code=0 / message='ok' / id 为正整数且大于基线最大 id",
            create_resp.status_code == 200
            and create_json.get("code") == 0
            and create_json.get("message") == "ok"
            and isinstance(new_id, int)
            and new_id > max_staff_before,
            f"status={create_resp.status_code} id={new_id} body={create_resp.text[:400]}",
        )
        rec.check(
            "① data 字段：name/phone='13700000009'/areaId=2/areaName='实验楼'/enabled=1",
            create_data.get("name") == TEMP_NAME
            and create_data.get("phone") == "13700000009"
            and create_data.get("areaId") == 2
            and create_data.get("areaName") == "实验楼"
            and create_data.get("enabled") == 1,
            f"data={create_data}",
        )

        # ---- ② 人员档案列表 ----
        list_resp = client.get("/staff?includeDisabled=true", headers=headers)
        list_json = list_resp.json() if list_resp.content else {}
        list_items = list_json.get("data") or []
        new_item = next((s for s in list_items if s.get("id") == new_id), None)
        rec.note(
            "② GET /api/v1/staff?includeDisabled=true（新增后）",
            f"- HTTP {list_resp.status_code} / code={list_json.get('code')} / 共 {len(list_items)} 项\n"
            f"- 新人员项：`{new_item}`",
        )
        rec.check(
            "② includeDisabled=true：HTTP 200 / code=0 / 较基线多 1 项且含新人员字段同上",
            list_resp.status_code == 200
            and list_json.get("code") == 0
            and len(list_items) == staff_count_before + 1
            and new_item is not None
            and new_item.get("name") == TEMP_NAME
            and new_item.get("phone") == "13700000009"
            and new_item.get("areaId") == 2
            and new_item.get("areaName") == "实验楼"
            and new_item.get("enabled") == 1,
            f"len={len(list_items)} item={new_item}",
        )

        # ---- ③ 修改人员 ----
        update_body = {"name": TEMP_NAME_NEW, "phone": "13700000010", "areaId": 3}
        update_resp = client.put(f"/staff/{new_id}", json=update_body, headers=headers)
        update_json = update_resp.json() if update_resp.content else {}
        update_data = update_json.get("data") or {}
        rec.note(
            "③ PUT /api/v1/staff/{id} 修改人员",
            f"- 请求 body：`{json.dumps(update_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {update_resp.status_code}\n```json\n{json.dumps(update_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "③ 修改人员：HTTP 200 / code=0 / message='ok' / id 不变 / name=新名 / phone='13700000010' / areaId=3 / areaName='宿舍区' / enabled 仍 1",
            update_resp.status_code == 200
            and update_json.get("code") == 0
            and update_json.get("message") == "ok"
            and update_data.get("id") == new_id
            and update_data.get("name") == TEMP_NAME_NEW
            and update_data.get("phone") == "13700000010"
            and update_data.get("areaId") == 3
            and update_data.get("areaName") == "宿舍区"
            and update_data.get("enabled") == 1,
            f"status={update_resp.status_code} data={update_data} body={update_resp.text[:400]}",
        )

        # ---- ④ 修改后列表 ----
        list2_resp = client.get("/staff?includeDisabled=true", headers=headers)
        list2_json = list2_resp.json() if list2_resp.content else {}
        list2_items = list2_json.get("data") or []
        updated_item = next((s for s in list2_items if s.get("id") == new_id), None)
        rec.note(
            "④ GET /api/v1/staff?includeDisabled=true（修改后）",
            f"- HTTP {list2_resp.status_code} / code={list2_json.get('code')} / 修改后项：`{updated_item}`",
        )
        rec.check(
            "④ includeDisabled=true 反映新值（name=新名 / phone='13700000010' / areaId=3 / areaName='宿舍区'）",
            list2_resp.status_code == 200
            and list2_json.get("code") == 0
            and updated_item is not None
            and updated_item.get("name") == TEMP_NAME_NEW
            and updated_item.get("phone") == "13700000010"
            and updated_item.get("areaId") == 3
            and updated_item.get("areaName") == "宿舍区",
            f"updated_item={updated_item}",
        )

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute("SELECT id, name, phone, area_id, enabled FROM staff WHERE id=%s", (new_id,))
            staff_row = cur.fetchone()
            cur.execute(
                "SELECT id, user_id, module, action, target_type, target_id, success, detail "
                "FROM system_log WHERE module='account' AND target_type='staff' AND target_id=%s ORDER BY id",
                (str(new_id),),
            )
            log_rows = cur.fetchall()
        parsed = []
        for r in log_rows:
            try:
                parsed.append(json.loads(r["detail"]) if r["detail"] else None)
            except Exception:
                parsed.append(r["detail"])
        rec.note(
            "数据库记录：staff 行与 system_log",
            f"- staff 行：`{staff_row}`\n"
            f"- 日志行：`{json.dumps(log_rows, ensure_ascii=False, default=str)}`\n"
            f"- detail 解析：`{parsed}`",
        )
        rec.check(
            "DB：staff 行 name=新名 / phone='13700000010' / area_id=3 / enabled=1",
            staff_row is not None
            and staff_row["name"] == TEMP_NAME_NEW
            and staff_row["phone"] == "13700000010"
            and staff_row["area_id"] == 3
            and staff_row["enabled"] == 1,
            f"staff_row={staff_row}",
        )
        rec.check(
            "DB：system_log 新增 2 行 staff.create/staff.update（module=account/user_id=1/target_type=staff/target_id=str(id)/success=1）",
            len(log_rows) == 2
            and [r["action"] for r in log_rows] == ["staff.create", "staff.update"]
            and all(
                r["module"] == "account"
                and r["user_id"] == 1
                and r["target_type"] == "staff"
                and r["target_id"] == str(new_id)
                and r["success"] == 1
                for r in log_rows
            ),
            f"logs={log_rows}",
        )
        rec.check(
            "DB：staff.create detail.name=原姓名，staff.update detail.name=新姓名",
            len(parsed) == 2
            and isinstance(parsed[0], dict)
            and parsed[0].get("name") == TEMP_NAME
            and isinstance(parsed[1], dict)
            and parsed[1].get("name") == TEMP_NAME_NEW,
            f"parsed={parsed}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            try:
                with conn.cursor() as cur:
                    if new_id is None:
                        cur.execute("SELECT id FROM staff WHERE name IN (%s, %s)", (TEMP_NAME, TEMP_NAME_NEW))
                        ids = [r["id"] for r in cur.fetchall()]
                    else:
                        ids = [new_id]
                    for sid in ids:
                        cur.execute(
                            "DELETE FROM system_log WHERE module='account' AND target_type='staff' AND target_id=%s",
                            (str(sid),),
                        )
                        cur.execute("DELETE FROM staff WHERE id=%s", (sid,))
                    cur.execute("SELECT COUNT(*) AS c FROM staff")
                    staff_cleanup = cur.fetchone()["c"]
                    cur.execute("SELECT COUNT(*) AS c FROM system_log")
                    log_cleanup = cur.fetchone()["c"]
                rec.check(
                    "收尾：清理临时人员与日志后 staff 总数与 system_log 总数恢复执行前",
                    staff_cleanup == staff_count_before and log_cleanup == log_count_before,
                    f"staff={staff_count_before}->{staff_cleanup} log={log_count_before}->{log_cleanup}",
                )
            except Exception:
                pass
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-10-01(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
