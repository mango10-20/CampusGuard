r"""TC-10-03 离职后在岗列表（API）：admin 将 staff id=1（王强）置离职后，
默认 GET /staff 不再返回该人员，includeDisabled=true 可查，历史复核 staffName 保留；
恢复在职后默认列表重新包含，写 2 条 staff.status 日志。

断言来源：openspec/specs/account-management/spec.md「人员在离职状态 / 办理离职与恢复在职、离职人员历史姓名保留」、
docs/course/测试用例表.md TC-10-03。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-10-03.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-10-03_{RUN_TS}.md"
STAFF_ID = 1
EVENT_ID = 176
MSG_OK = "ok"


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
            f"# TC-10-03 执行报告（API） {RUN_TS}",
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


def test_TC_10_03_staff_disable_list_and_history():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-10-03.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    disabled_by_test = False
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM staff")
            staff_count_before = cur.fetchone()["c"]
            cur.execute("SELECT id, name, phone, area_id, enabled FROM staff WHERE id=%s", (STAFF_ID,))
            staff_before = cur.fetchone()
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
            f"- staff id=1：`{staff_before}`\n"
            f"- staff 总数：{staff_count_before}；system_log 总数/最大 id：{log_count_before}/{log_max_before}",
        )
        rec.check(
            "前置：admin 登录成功；staff id=1 王强 enabled=1/area_id=1；baseline staff 9 人",
            admin_resp.status_code == 200
            and admin_json.get("code") == 0
            and len(admin_token) > 0
            and staff_count_before == 9
            and staff_before is not None
            and staff_before["name"] == "王强"
            and staff_before["enabled"] == 1
            and staff_before["area_id"] == 1,
            f"status={admin_resp.status_code} staff_before={staff_before} count={staff_count_before}",
        )

        # 基线事件详情复核人员应为王强
        event_before = client.get(f"/events/{EVENT_ID}", headers=headers)
        event_before_json = event_before.json() if event_before.content else {}
        reviews_before = (event_before_json.get("data") or {}).get("reviews") or []
        review_before = next((rv for rv in reviews_before if rv.get("staffId") == STAFF_ID), None)
        rec.note(
            "前置：事件 176 详情中的历史复核",
            f"- HTTP {event_before.status_code} / code={event_before_json.get('code')} / reviews={json.dumps(reviews_before, ensure_ascii=False)[:400]}",
        )
        rec.check(
            "前置：事件 176 历史复核含 staffId=1、staffName='王强'",
            event_before.status_code == 200
            and event_before_json.get("code") == 0
            and review_before is not None
            and review_before.get("staffName") == "王强",
            f"status={event_before.status_code} review_before={review_before}",
        )

        # ---- ① 置离职 ----
        disable_resp = client.patch(f"/staff/{STAFF_ID}/status", json={"enabled": 0}, headers=headers)
        disable_json = disable_resp.json() if disable_resp.content else {}
        disable_data = disable_json.get("data") or {}
        disabled_by_test = True
        rec.note(
            "① PATCH /api/v1/staff/1/status body {'enabled': 0}",
            f"- 响应：HTTP {disable_resp.status_code}\n```json\n{json.dumps(disable_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "① 置离职：HTTP 200 / code=0 / message='ok' / data.id=1 / data.name='王强' / data.enabled=0",
            disable_resp.status_code == 200
            and disable_json.get("code") == 0
            and disable_json.get("message") == MSG_OK
            and disable_data.get("id") == STAFF_ID
            and disable_data.get("name") == "王强"
            and disable_data.get("enabled") == 0,
            f"status={disable_resp.status_code} data={disable_data}",
        )

        # ---- ② 默认列表 ----
        staff_resp = client.get("/staff", headers=headers)
        staff_json = staff_resp.json() if staff_resp.content else {}
        staff_items = staff_json.get("data") or []
        keys_ok = all(set(it.keys()) == {"id", "name"} for it in staff_items)
        rec.note(
            "② 默认 GET /api/v1/staff（离职后）",
            f"- HTTP {staff_resp.status_code} / code={staff_json.get('code')} / 共 {len(staff_items)} 项 / ids={[it.get('id') for it in staff_items]}",
        )
        rec.check(
            "② 默认 GET /staff：HTTP 200 / code=0 / 每项仅 {id,name} / 不含 id=1（共 8 项）",
            staff_resp.status_code == 200
            and staff_json.get("code") == 0
            and keys_ok
            and len(staff_items) == staff_count_before - 1
            and all(it.get("id") != STAFF_ID for it in staff_items),
            f"len={len(staff_items)} keys_ok={keys_ok} ids={[it.get('id') for it in staff_items]}",
        )
        area_resp = client.get("/staff?areaId=1", headers=headers)
        area_json = area_resp.json() if area_resp.content else {}
        area_items = area_json.get("data") or []
        rec.note(
            "② GET /api/v1/staff?areaId=1（离职后）",
            f"- HTTP {area_resp.status_code} / code={area_json.get('code')} / 共 {len(area_items)} 项 / ids={[it.get('id') for it in area_items]}",
        )
        rec.check(
            "② GET /staff?areaId=1 不含 id=1",
            area_resp.status_code == 200
            and area_json.get("code") == 0
            and all(it.get("id") != STAFF_ID for it in area_items),
            f"ids={[it.get('id') for it in area_items]}",
        )

        # ---- ③ includeDisabled ----
        inc_resp = client.get("/staff?includeDisabled=true", headers=headers)
        inc_json = inc_resp.json() if inc_resp.content else {}
        inc_items = inc_json.get("data") or []
        inc_item = next((it for it in inc_items if it.get("id") == STAFF_ID), None)
        inc_area_resp = client.get("/staff?includeDisabled=true&areaId=1", headers=headers)
        inc_area_json = inc_area_resp.json() if inc_area_resp.content else {}
        inc_area_items = inc_area_json.get("data") or []
        rec.note(
            "③ GET /api/v1/staff?includeDisabled=true 与 areaId=1",
            f"- 全量：HTTP {inc_resp.status_code} / code={inc_json.get('code')} / 共 {len(inc_items)} 项 / id=1 项=`{inc_item}`\n"
            f"- areaId=1：HTTP {inc_area_resp.status_code} / ids={[it.get('id') for it in inc_area_items]}",
        )
        rec.check(
            "③ includeDisabled=true：HTTP 200 / code=0 / 含 id=1 且 name='王强'、enabled=0、areaId=1、areaName='教学楼'",
            inc_resp.status_code == 200
            and inc_json.get("code") == 0
            and len(inc_items) == staff_count_before
            and inc_item is not None
            and inc_item.get("name") == "王强"
            and inc_item.get("enabled") == 0
            and inc_item.get("areaId") == 1
            and inc_item.get("areaName") == "教学楼",
            f"item={inc_item} len={len(inc_items)}",
        )
        rec.check(
            "③ includeDisabled=true&areaId=1 含 id=1",
            inc_area_resp.status_code == 200
            and inc_area_json.get("code") == 0
            and any(it.get("id") == STAFF_ID for it in inc_area_items),
            f"ids={[it.get('id') for it in inc_area_items]}",
        )

        # ---- ④ 历史复核姓名保留 ----
        event_resp = client.get(f"/events/{EVENT_ID}", headers=headers)
        event_json = event_resp.json() if event_resp.content else {}
        reviews = (event_json.get("data") or {}).get("reviews") or []
        review = next((rv for rv in reviews if rv.get("staffId") == STAFF_ID), None)
        rec.note(
            "④ GET /api/v1/events/176（离职后）",
            f"- HTTP {event_resp.status_code} / code={event_json.get('code')} / 对应复核={json.dumps(review, ensure_ascii=False)}",
        )
        rec.check(
            "④ 事件详情 reviews 中 staffId=1 的记录 staffName 仍为 '王强'",
            event_resp.status_code == 200
            and event_json.get("code") == 0
            and review is not None
            and review.get("staffId") == STAFF_ID
            and review.get("staffName") == "王强",
            f"status={event_resp.status_code} review={review}",
        )

        # 数据库：离职期间 enabled=0
        with conn.cursor() as cur:
            cur.execute("SELECT enabled FROM staff WHERE id=%s", (STAFF_ID,))
            enabled_disabled = cur.fetchone()["enabled"]
        rec.check(
            "DB：离职期间 staff id=1 enabled=0",
            enabled_disabled == 0,
            f"enabled={enabled_disabled}",
        )

        # ---- ⑤ 恢复在职 ----
        enable_resp = client.patch(f"/staff/{STAFF_ID}/status", json={"enabled": 1}, headers=headers)
        enable_json = enable_resp.json() if enable_resp.content else {}
        enable_data = enable_json.get("data") or {}
        disabled_by_test = False
        rec.note(
            "⑤ PATCH /api/v1/staff/1/status body {'enabled': 1}",
            f"- 响应：HTTP {enable_resp.status_code}\n```json\n{json.dumps(enable_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "⑤ 恢复在职：HTTP 200 / code=0 / data.enabled=1",
            enable_resp.status_code == 200
            and enable_json.get("code") == 0
            and enable_data.get("enabled") == 1,
            f"status={enable_resp.status_code} data={enable_data}",
        )
        staff2_resp = client.get("/staff", headers=headers)
        staff2_json = staff2_resp.json() if staff2_resp.content else {}
        staff2_items = staff2_json.get("data") or []
        rec.check(
            "⑤ 默认 GET /staff 重新包含 id=1（共 9 项）",
            staff2_resp.status_code == 200
            and staff2_json.get("code") == 0
            and len(staff2_items) == staff_count_before
            and any(it.get("id") == STAFF_ID for it in staff2_items),
            f"len={len(staff2_items)} ids={[it.get('id') for it in staff2_items]}",
        )

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute("SELECT id, name, enabled, area_id FROM staff WHERE id=%s", (STAFF_ID,))
            staff_after = cur.fetchone()
            cur.execute(
                "SELECT id, user_id, module, action, target_type, target_id, success, detail "
                "FROM system_log WHERE module='account' AND action='staff.status' AND target_id=%s ORDER BY id",
                (str(STAFF_ID),),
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
            f"- staff id=1：`{staff_after}`\n"
            f"- 日志行：`{json.dumps(log_rows, ensure_ascii=False, default=str)}`\n"
            f"- detail 解析：`{parsed}`",
        )
        rec.check(
            "DB：恢复后 staff id=1 enabled=1、name='王强'、area_id=1",
            staff_after is not None
            and staff_after["enabled"] == 1
            and staff_after["name"] == "王强"
            and staff_after["area_id"] == 1,
            f"staff_after={staff_after}",
        )
        rec.check(
            "DB：system_log 新增 2 行 staff.status（module=account/user_id=1/target_type=staff/target_id='1'/success=1）",
            len(log_rows) == 2
            and all(
                r["module"] == "account"
                and r["action"] == "staff.status"
                and r["user_id"] == 1
                and r["target_type"] == "staff"
                and r["target_id"] == "1"
                and r["success"] == 1
                for r in log_rows
            ),
            f"logs={log_rows}",
        )
        rec.check(
            "DB：2 条 staff.status detail 解析分别含 name='王强' 与 enabled=0 / enabled=1",
            len(parsed) == 2
            and isinstance(parsed[0], dict)
            and parsed[0].get("name") == "王强"
            and parsed[0].get("enabled") == 0
            and isinstance(parsed[1], dict)
            and parsed[1].get("name") == "王强"
            and parsed[1].get("enabled") == 1,
            f"parsed={parsed}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            try:
                with conn.cursor() as cur:
                    if disabled_by_test:
                        cur.execute("UPDATE staff SET enabled=1 WHERE id=%s", (STAFF_ID,))
                    cur.execute(
                        "DELETE FROM system_log WHERE module='account' AND action='staff.status' AND target_id=%s AND id > %s",
                        (str(STAFF_ID), log_max_before),
                    )
                    cur.execute("SELECT enabled FROM staff WHERE id=%s", (STAFF_ID,))
                    staff_enabled_cleanup = cur.fetchone()["enabled"]
                    cur.execute("SELECT COUNT(*) AS c FROM system_log")
                    log_cleanup = cur.fetchone()["c"]
                rec.check(
                    "收尾：恢复 staff id=1 在职并清理本次 staff.status 日志后计数恢复",
                    staff_enabled_cleanup == 1 and log_cleanup == log_count_before,
                    f"enabled={staff_enabled_cleanup} log={log_count_before}->{log_cleanup}",
                )
            except Exception:
                pass
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-10-03(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
