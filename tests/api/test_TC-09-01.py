r"""TC-09-01 新增/编辑区域（API）：admin 新增区域返回 200 且不可派发，
PUT 修改名称与启用状态后列表反映新值，写 area.create/area.update 日志。

断言来源：openspec/specs/camera-config/spec.md「责任区域新增与修改 / 新增与修改区域成功」、
「责任区域列表查询」、docs/course/测试用例表.md TC-09-01。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-09-01.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-09-01_{RUN_TS}.md"
AREA_CODE = f"AREA-TC0901_{RUN_TS}"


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
            f"# TC-09-01 执行报告（API） {RUN_TS}",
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


def test_TC_09_01_area_create_update():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-09-01.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    new_id = None
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM area")
            area_count_before = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM area")
            max_area_before = cur.fetchone()["m"]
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
            f"- area 总数：{area_count_before}，最大 id：{max_area_before}\n"
            f"- system_log 总数/最大 id：{log_count_before}/{log_max_before}",
        )
        rec.check(
            "前置：admin 登录成功，baseline 6 个区域且最大 id=6",
            admin_resp.status_code == 200
            and admin_json.get("code") == 0
            and len(admin_token) > 0
            and area_count_before == 6
            and max_area_before == 6,
            f"status={admin_resp.status_code} area_count={area_count_before} max={max_area_before}",
        )

        # ---- ① 新增区域 ----
        create_body = {
            "code": AREA_CODE,
            "name": "测试区域",
            "description": "临时",
            "enabled": 1,
        }
        create_resp = client.post("/areas", json=create_body, headers=headers)
        create_json = create_resp.json() if create_resp.content else {}
        create_data = create_json.get("data") or {}
        new_id = create_data.get("id")
        rec.note(
            "① POST /api/v1/areas 新增区域",
            f"- 请求 body：`{json.dumps(create_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {create_resp.status_code}\n```json\n{json.dumps(create_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "① HTTP 200 / code=0 / message='ok' / data.id 为正整数且大于基线最大 id",
            create_resp.status_code == 200
            and create_json.get("code") == 0
            and create_json.get("message") == "ok"
            and isinstance(new_id, int)
            and new_id > max_area_before,
            f"status={create_resp.status_code} id={new_id} body={create_resp.text[:400]}",
        )
        rec.check(
            "① 新区域字段：code=唯一编码/name='测试区域'/description='临时'/enabled=1/postAccountId=null/postAccountName=null/staffCount=0/cameraCount=0/assignable=false",
            create_data.get("code") == AREA_CODE
            and create_data.get("name") == "测试区域"
            and create_data.get("description") == "临时"
            and create_data.get("enabled") == 1
            and create_data.get("postAccountId") is None
            and create_data.get("postAccountName") is None
            and create_data.get("staffCount") == 0
            and create_data.get("cameraCount") == 0
            and create_data.get("assignable") is False,
            f"data={create_data}",
        )

        # ---- ② 列表查询 ----
        list_resp = client.get("/areas", headers=headers)
        list_json = list_resp.json() if list_resp.content else {}
        list_items = list_json.get("data") or []
        ids_ordered = [a.get("id") for a in list_items]
        new_item = next((a for a in list_items if a.get("id") == new_id), None)
        lab_item = next((a for a in list_items if a.get("id") == 2), None)
        rec.note(
            "② GET /api/v1/areas（新增后）",
            f"- 响应：HTTP {list_resp.status_code} / code={list_json.get('code')} / 共 {len(list_items)} 项\n"
            f"- 新区域项：`{new_item}`\n"
            f"- 实验楼项：`{lab_item}`",
        )
        rec.check(
            "② GET /api/v1/areas：HTTP 200 / code=0 / 共 7 项且按 id 升序 / 含新区域且字段同上",
            list_resp.status_code == 200
            and list_json.get("code") == 0
            and len(list_items) == 7
            and ids_ordered == sorted(ids_ordered)
            and new_item is not None
            and new_item.get("code") == AREA_CODE
            and new_item.get("name") == "测试区域"
            and new_item.get("description") == "临时"
            and new_item.get("enabled") == 1
            and new_item.get("postAccountId") is None
            and new_item.get("postAccountName") is None
            and new_item.get("staffCount") == 0
            and new_item.get("cameraCount") == 0
            and new_item.get("assignable") is False,
            f"len={len(list_items)} ids={ids_ordered} new={new_item}",
        )
        rec.check(
            "② 列表显示主责岗位账号/人员数/摄像头数/可派发标记：实验楼 postAccountName='实验楼保安亭'、staffCount=1、cameraCount=1、assignable=true",
            lab_item is not None
            and lab_item.get("name") == "实验楼"
            and lab_item.get("postAccountName") == "实验楼保安亭"
            and lab_item.get("staffCount") == 1
            and lab_item.get("cameraCount") == 1
            and lab_item.get("assignable") is True,
            f"lab_item={lab_item}",
        )

        # ---- ③ 修改区域 ----
        update_body = {
            "code": AREA_CODE,
            "name": "测试区域二",
            "description": "临时",
            "enabled": 0,
        }
        update_resp = client.put(f"/areas/{new_id}", json=update_body, headers=headers)
        update_json = update_resp.json() if update_resp.content else {}
        update_data = update_json.get("data") or {}
        rec.note(
            "③ PUT /api/v1/areas/{id} 修改区域",
            f"- 请求 body：`{json.dumps(update_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {update_resp.status_code}\n```json\n{json.dumps(update_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "③ PUT 区域：HTTP 200 / code=0 / message='ok' / id 不变 / code 不变 / name='测试区域二' / enabled=0 / assignable=false",
            update_resp.status_code == 200
            and update_json.get("code") == 0
            and update_json.get("message") == "ok"
            and update_data.get("id") == new_id
            and update_data.get("code") == AREA_CODE
            and update_data.get("name") == "测试区域二"
            and update_data.get("enabled") == 0
            and update_data.get("assignable") is False,
            f"status={update_resp.status_code} data={update_data} body={update_resp.text[:400]}",
        )

        # ---- ④ 修改后列表 ----
        list2_resp = client.get("/areas", headers=headers)
        list2_json = list2_resp.json() if list2_resp.content else {}
        list2_items = list2_json.get("data") or []
        updated_item = next((a for a in list2_items if a.get("id") == new_id), None)
        rec.note(
            "④ GET /api/v1/areas（修改后）",
            f"- 响应：HTTP {list2_resp.status_code} / code={list2_json.get('code')} / 共 {len(list2_items)} 项\n"
            f"- 修改后区域项：`{updated_item}`",
        )
        rec.check(
            "④ 列表该区域 name='测试区域二' / enabled=0 / code=唯一编码 / assignable=false",
            list2_resp.status_code == 200
            and list2_json.get("code") == 0
            and len(list2_items) == 7
            and updated_item is not None
            and updated_item.get("name") == "测试区域二"
            and updated_item.get("enabled") == 0
            and updated_item.get("code") == AREA_CODE
            and updated_item.get("assignable") is False,
            f"updated_item={updated_item}",
        )

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, code, name, description, enabled FROM area WHERE id=%s",
                (new_id,),
            )
            area_row = cur.fetchone()
            cur.execute(
                "SELECT id, user_id, module, action, target_type, target_id, success, detail "
                "FROM system_log WHERE module='camera' AND target_type='area' AND target_id=%s ORDER BY id",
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
            "数据库记录：area 行与 system_log",
            f"- area 行：`{area_row}`\n"
            f"- 日志行：`{json.dumps(log_rows, ensure_ascii=False, default=str)}`\n"
            f"- detail 解析：`{parsed}`",
        )
        rec.check(
            "DB：area 行 name='测试区域二' / enabled=0 / description='临时' / code=唯一编码",
            area_row is not None
            and area_row["name"] == "测试区域二"
            and area_row["enabled"] == 0
            and area_row["description"] == "临时"
            and area_row["code"] == AREA_CODE,
            f"area_row={area_row}",
        )
        rec.check(
            "DB：system_log 新增 2 行 area.create/area.update（module=camera/user_id=1/target_type=area/target_id=str(id)/success=1）",
            len(log_rows) == 2
            and [r["action"] for r in log_rows] == ["area.create", "area.update"]
            and all(
                r["module"] == "camera"
                and r["user_id"] == 1
                and r["target_type"] == "area"
                and r["target_id"] == str(new_id)
                and r["success"] == 1
                for r in log_rows
            ),
            f"logs={log_rows}",
        )
        rec.check(
            "DB：area.create detail 含 code 与 name='测试区域'，area.update detail 含 code 与 name='测试区域二'",
            len(parsed) == 2
            and isinstance(parsed[0], dict)
            and parsed[0].get("code") == AREA_CODE
            and parsed[0].get("name") == "测试区域"
            and isinstance(parsed[1], dict)
            and parsed[1].get("code") == AREA_CODE
            and parsed[1].get("name") == "测试区域二",
            f"parsed={parsed}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            try:
                with conn.cursor() as cur:
                    if new_id is None:
                        cur.execute("SELECT id FROM area WHERE code=%s", (AREA_CODE,))
                        ids = [r["id"] for r in cur.fetchall()]
                    else:
                        ids = [new_id]
                    for aid in ids:
                        cur.execute(
                            "DELETE FROM system_log WHERE module='camera' AND target_type='area' AND target_id=%s",
                            (str(aid),),
                        )
                        cur.execute("DELETE FROM area WHERE id=%s", (aid,))
                    cur.execute("SELECT COUNT(*) AS c FROM area")
                    area_count_cleanup = cur.fetchone()["c"]
                    cur.execute("SELECT COUNT(*) AS c FROM system_log")
                    log_count_cleanup = cur.fetchone()["c"]
                rec.check(
                    "收尾：清理临时区域与日志后 area 总数与 system_log 总数恢复执行前",
                    area_count_cleanup == area_count_before and log_count_cleanup == log_count_before,
                    f"area={area_count_before}->{area_count_cleanup} log={log_count_before}->{log_count_cleanup}",
                )
            except Exception:
                pass
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-09-01(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
