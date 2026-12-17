r"""TC-03-03 岗位账号区域边界（API 部分）：post-lab 仅见实验楼（区域 2）事件、
其他区域事件不可见，且 admin 同查询可见多区域；第二岗位账号 post-gate 交叉验证。

断言来源：openspec/specs/event-review/spec.md「事件列表查询」及
「岗位账号只看到本区域事件」Scenario、docs/04-接口契约.md §5、
docs/course/测试用例表.md TC-03-03、tests/CASES.md TC-03-03。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-03-03.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-03-03_{RUN_TS}.md"

AREA2_ALL_IDS = [171, 178, 173, 181]
AREA2_PENDING_IDS = [171, 173]
AREA6_ALL_IDS = [174, 176]
AREA6_PENDING_IDS = [174]
ADMIN_PENDING_IDS = [170, 171, 172, 173, 174, 175]
ALL_EVENT_IDS = [170, 171, 172, 173, 174, 175, 176, 177, 178, 179, 180, 181, 182]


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
            f"# TC-03-03 执行报告（API） {RUN_TS}",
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


def _login(client, username, password):
    resp = client.post("/auth/login", json={"username": username, "password": password})
    body = resp.json() if resp.content else {}
    data = body.get("data") if isinstance(body.get("data"), dict) else {}
    return resp, body, data


def _list_events(client, token, params):
    resp = client.get("/events", params=params, headers={"Authorization": f"Bearer {token}"})
    body = resp.json() if resp.content else {}
    data = body.get("data") if isinstance(body.get("data"), dict) else {}
    return resp, body, data


def _ids(data):
    return [item.get("id") for item in (data.get("items") or [])]


def test_TC_03_03_area_boundary():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-03-03.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS cnt FROM event")
            event_total = cur.fetchone()["cnt"]
            cur.execute(
                "SELECT e.id, e.event_no, e.event_type, e.event_level, e.status, "
                "c.id AS camera_id, c.code AS camera_code, c.name AS camera_name, c.area_id, a.name AS area_name "
                "FROM event e JOIN camera c ON c.id = e.camera_id LEFT JOIN area a ON a.id = c.area_id "
                "ORDER BY e.start_time DESC, e.id DESC"
            )
            all_rows = cur.fetchall()
            cur.execute(
                "SELECT e.id FROM event e JOIN camera c ON c.id = e.camera_id "
                "WHERE c.area_id = 2 ORDER BY e.start_time DESC, e.id DESC"
            )
            area2_ids_db = [r["id"] for r in cur.fetchall()]
            cur.execute(
                "SELECT e.id FROM event e JOIN camera c ON c.id = e.camera_id "
                "WHERE c.area_id = 6 ORDER BY e.start_time DESC, e.id DESC"
            )
            area6_ids_db = [r["id"] for r in cur.fetchall()]
            cur.execute("SELECT id, code, name, area_id FROM camera WHERE area_id = 2 ORDER BY id")
            area2_cams = cur.fetchall()
            cur.execute("SELECT id, code, name, area_id FROM camera WHERE area_id = 6 ORDER BY id")
            area6_cams = cur.fetchall()
            cur.execute(
                "SELECT id, username, account_type, area_id, status, staff_id, deleted_at "
                "FROM user WHERE username IN ('admin', 'post-lab', 'post-gate') ORDER BY id"
            )
            users = {r["username"]: r for r in cur.fetchall()}

        area2_set = set(area2_ids_db)
        area6_set = set(area6_ids_db)
        all_id_set = {r["id"] for r in all_rows}
        other_area_ids = sorted(all_id_set - area2_set)
        rec.note(
            "前置：事件区域分布与账号基线",
            f"- event 总数：{event_total}；全部 id：`{sorted(all_id_set)}`\n"
            f"- 区域 2 事件（倒序）：`{area2_ids_db}`；区域 2 摄像头：`{json.dumps(area2_cams, ensure_ascii=False, default=str)}`\n"
            f"- 区域 6 事件（倒序）：`{area6_ids_db}`；区域 6 摄像头：`{json.dumps(area6_cams, ensure_ascii=False, default=str)}`\n"
            f"- 其他区域事件 id（9 条）：`{other_area_ids}`\n"
            f"- user(admin)：`{json.dumps(users.get('admin'), ensure_ascii=False, default=str)}`\n"
            f"- user(post-lab)：`{json.dumps(users.get('post-lab'), ensure_ascii=False, default=str)}`\n"
            f"- user(post-gate)：`{json.dumps(users.get('post-gate'), ensure_ascii=False, default=str)}`",
        )
        rec.check(
            "前置：event 共 13 条，区域 2 为 [171,178,173,181]、区域 6 为 [174,176]",
            event_total == 13
            and area2_ids_db == AREA2_ALL_IDS
            and area6_ids_db == AREA6_ALL_IDS,
            f"event_total={event_total} area2={area2_ids_db} area6={area6_ids_db}",
        )
        rec.check(
            "前置：区域 2 仅 CAM-02(id=2)，区域 6 仅 CAM-06(id=6)；post-lab(area 2)/post-gate(area 6)/admin 启用",
            len(area2_cams) == 1
            and area2_cams[0]["id"] == 2
            and area2_cams[0]["code"] == "CAM-02"
            and len(area6_cams) == 1
            and area6_cams[0]["id"] == 6
            and area6_cams[0]["code"] == "CAM-06"
            and users.get("post-lab", {}).get("account_type") == "post"
            and users.get("post-lab", {}).get("area_id") == 2
            and users.get("post-lab", {}).get("status") == 1
            and users.get("post-lab", {}).get("deleted_at") is None
            and users.get("post-gate", {}).get("account_type") == "post"
            and users.get("post-gate", {}).get("area_id") == 6
            and users.get("post-gate", {}).get("status") == 1
            and users.get("post-gate", {}).get("deleted_at") is None
            and users.get("admin", {}).get("status") == 1
            and users.get("admin", {}).get("account_type") == "personal",
            f"area2_cams={area2_cams} area6_cams={area6_cams} users={users}",
        )

        # ---- 登录三个账号 ----
        resp_pl, body_pl, data_pl = _login(client, "post-lab", "Post@123")
        token_pl = data_pl.get("token")
        user_pl = data_pl.get("user") if isinstance(data_pl.get("user"), dict) else {}
        rec.note(
            "① post-lab 登录请求与响应摘要",
            f"- 请求：`POST {BASE}/auth/login` body=`{{\"username\":\"post-lab\",\"password\":\"***\"}}`\n"
            f"- 响应：HTTP {resp_pl.status_code} code={body_pl.get('code')}\n"
            f"- user：`{json.dumps(user_pl, ensure_ascii=False)}`",
        )
        rec.check(
            "① post-lab 登录 HTTP 200 / code == 0 / token 非空",
            resp_pl.status_code == 200
            and body_pl.get("code") == 0
            and isinstance(token_pl, str)
            and len(token_pl) > 0,
            f"status={resp_pl.status_code} body={resp_pl.text[:400]}",
        )
        rec.check(
            "① post-lab user.accountType == post、areaId == 2、needSelectStaff == true",
            user_pl.get("username") == "post-lab"
            and user_pl.get("accountType") == "post"
            and user_pl.get("areaId") == 2
            and user_pl.get("needSelectStaff") is True,
            f"user={user_pl}",
        )

        resp_ad, body_ad, data_ad = _login(client, "admin", "Admin@123")
        token_ad = data_ad.get("token")
        resp_pg, body_pg, data_pg = _login(client, "post-gate", "Post@123")
        token_pg = data_pg.get("token")
        rec.check(
            "admin 与 post-gate 登录成功（HTTP 200 / code == 0 / token 非空，post-gate user.areaId == 6）",
            resp_ad.status_code == 200
            and body_ad.get("code") == 0
            and isinstance(token_ad, str)
            and len(token_ad) > 0
            and resp_pg.status_code == 200
            and body_pg.get("code") == 0
            and isinstance(token_pg, str)
            and len(token_pg) > 0
            and (data_pg.get("user") or {}).get("areaId") == 6,
            f"admin={resp_ad.status_code}/{body_ad.get('code')} post-gate={resp_pg.status_code}/{body_pg.get('code')} "
            f"pg_user={(data_pg.get('user') or {})}",
        )

        # ---- ② post-lab 默认待复核列表 ----
        resp, body, data = _list_events(client, token_pl, {"status": "pending"})
        items = data.get("items") or []
        rec.note(
            "② post-lab GET /events?status=pending 请求与响应摘要",
            f"- 请求：`GET {BASE}/events?status=pending`\n"
            f"- 响应：HTTP {resp.status_code} code={body.get('code')} total={data.get('total')} "
            f"page={data.get('page')} size={data.get('size')}\n"
            f"- items：`{json.dumps([{'id': i.get('id'), 'eventNo': i.get('eventNo'), 'cameraId': i.get('cameraId'), 'cameraName': i.get('cameraName'), 'status': i.get('status')} for i in items], ensure_ascii=False)}`",
        )
        rec.check(
            "② post-lab 待复核列表 HTTP 200 / code == 0",
            resp.status_code == 200 and body.get("code") == 0,
            f"status={resp.status_code} body={resp.text[:400]}",
        )
        rec.check(
            "② post-lab 待复核列表 total == 2、items[*].id == [171, 173]",
            data.get("total") == 2 and _ids(data) == AREA2_PENDING_IDS,
            f"total={data.get('total')} ids={_ids(data)}",
        )
        rec.check(
            "② 两项 cameraId 均为 2、cameraName 均为 实验楼 B204 化学实验室",
            len(items) == 2
            and all(i.get("cameraId") == 2 and i.get("cameraName") == "实验楼 B204 化学实验室" for i in items),
            f"cameras={[(i.get('cameraId'), i.get('cameraName')) for i in items]}",
        )
        rec.check(
            "② post-lab 待复核列表不含任何其他区域事件 id（170/172/174/175）",
            not (set(_ids(data)) & set(other_area_ids)),
            f"ids={_ids(data)} other_area={other_area_ids}",
        )

        # ---- ③ post-lab 全量列表 ----
        resp, body, data = _list_events(client, token_pl, {})
        items = data.get("items") or []
        rec.note(
            "③ post-lab GET /events（不传 status）请求与响应摘要",
            f"- 请求：`GET {BASE}/events`\n"
            f"- 响应：HTTP {resp.status_code} code={body.get('code')} total={data.get('total')} "
            f"page={data.get('page')} size={data.get('size')}\n"
            f"- items：`{json.dumps([{'id': i.get('id'), 'eventNo': i.get('eventNo'), 'cameraId': i.get('cameraId'), 'status': i.get('status')} for i in items], ensure_ascii=False)}`",
        )
        rec.check(
            "③ post-lab 全量列表 total == 4（等于 DB 区域 2 事件数，而非全局 13）",
            resp.status_code == 200
            and body.get("code") == 0
            and data.get("total") == 4
            and data.get("total") == len(area2_ids_db),
            f"status={resp.status_code} total={data.get('total')} db_area2={len(area2_ids_db)}",
        )
        rec.check(
            "③ post-lab 全量列表 items[*].id == [171, 178, 173, 181] 且每项 cameraId == 2",
            _ids(data) == AREA2_ALL_IDS and all(i.get("cameraId") == 2 for i in items),
            f"ids={_ids(data)} cameras={[i.get('cameraId') for i in items]}",
        )
        rec.check(
            "③ post-lab 全量列表与其他区域 9 条事件 id 无交集",
            not (set(_ids(data)) & set(other_area_ids)),
            f"ids={_ids(data)} other_area={other_area_ids}",
        )

        # ---- ④ 状态 / 类型 / 等级筛选仍受区域约束 ----
        status_checks = [
            ({"status": "archived"}, 1, [181]),
            ({"status": "false_alarm"}, 0, []),
            ({"status": "processing"}, 1, [178]),
        ]
        for params, exp_total, exp_ids in status_checks:
            resp, body, data = _list_events(client, token_pl, params)
            rec.check(
                f"④ post-lab status={params['status']} 返回 HTTP 200 / total == {exp_total} / ids == {exp_ids}",
                resp.status_code == 200
                and body.get("code") == 0
                and data.get("total") == exp_total
                and _ids(data) == exp_ids,
                f"status={resp.status_code} total={data.get('total')} ids={_ids(data)}",
            )
        type_checks = [
            ({"eventType": "smoke"}, 2, [171, 178]),
            ({"eventType": "fall"}, 0, []),
        ]
        for params, exp_total, exp_ids in type_checks:
            resp, body, data = _list_events(client, token_pl, params)
            rec.check(
                f"④ post-lab eventType={params['eventType']} 返回 HTTP 200 / total == {exp_total} / ids == {exp_ids}",
                resp.status_code == 200
                and body.get("code") == 0
                and data.get("total") == exp_total
                and _ids(data) == exp_ids
                and all(i.get("cameraId") == 2 for i in (data.get("items") or [])),
                f"status={resp.status_code} total={data.get('total')} ids={_ids(data)} "
                f"cameras={[i.get('cameraId') for i in (data.get('items') or [])]}",
            )
        level_checks = [
            ({"level": "high"}, 4, [171, 178, 173, 181]),
            ({"level": "mid"}, 0, []),
        ]
        for params, exp_total, exp_ids in level_checks:
            resp, body, data = _list_events(client, token_pl, params)
            rec.check(
                f"④ post-lab level={params['level']} 返回 HTTP 200 / total == {exp_total} / ids == {exp_ids}",
                resp.status_code == 200
                and body.get("code") == 0
                and data.get("total") == exp_total
                and _ids(data) == exp_ids,
                f"status={resp.status_code} total={data.get('total')} ids={_ids(data)}",
            )

        # ---- ⑤ cameraId 参数不可越界 ----
        resp, body, data = _list_events(client, token_pl, {"cameraId": 1})
        rec.note(
            "⑤ post-lab cameraId=1 / cameraId=6 / cameraId=2 请求与响应",
            f"- cameraId=1：HTTP {resp.status_code} code={body.get('code')} total={data.get('total')} ids={_ids(data)}\n"
            f"- 响应体：`{resp.text[:400]}`",
        )
        rec.check(
            "⑤ post-lab cameraId=1（区域 1 摄像头）返回 HTTP 200 / code == 0 / total == 0 / items == []",
            resp.status_code == 200 and body.get("code") == 0 and data.get("total") == 0 and data.get("items") == [],
            f"status={resp.status_code} total={data.get('total')} items={data.get('items')}",
        )
        resp, body, data = _list_events(client, token_pl, {"cameraId": 6})
        rec.check(
            "⑤ post-lab cameraId=6（区域 6 摄像头）返回 HTTP 200 / code == 0 / total == 0 / items == []",
            resp.status_code == 200 and body.get("code") == 0 and data.get("total") == 0 and data.get("items") == [],
            f"status={resp.status_code} total={data.get('total')} items={data.get('items')}",
        )
        resp, body, data = _list_events(client, token_pl, {"cameraId": 2})
        rec.check(
            "⑤ post-lab cameraId=2（本区域摄像头）返回 total == 4 / ids == [171, 178, 173, 181]",
            resp.status_code == 200
            and body.get("code") == 0
            and data.get("total") == 4
            and _ids(data) == AREA2_ALL_IDS,
            f"status={resp.status_code} total={data.get('total')} ids={_ids(data)}",
        )

        # ---- ⑥ 关键字不可越界 ----
        resp, body, data = _list_events(client, token_pl, {"keyword": "实验楼"})
        rec.check(
            "⑥ post-lab keyword=实验楼 返回 total == 4、ids == [171, 178, 173, 181] 且每项 cameraId == 2",
            resp.status_code == 200
            and body.get("code") == 0
            and data.get("total") == 4
            and _ids(data) == AREA2_ALL_IDS
            and all(i.get("cameraId") == 2 for i in (data.get("items") or [])),
            f"status={resp.status_code} total={data.get('total')} ids={_ids(data)}",
        )
        for kw in ("第三教学楼", "AL-20261216-9001", "9001"):
            resp, body, data = _list_events(client, token_pl, {"keyword": kw})
            rec.note(
                f"⑥ post-lab keyword={kw} 请求与响应",
                f"- 请求：`GET {BASE}/events?keyword={kw}`\n- 响应：HTTP {resp.status_code} `{resp.text[:400]}`",
            )
            rec.check(
                f"⑥ post-lab keyword={kw} 返回 HTTP 200 / code == 0 / total == 0 / items == []",
                resp.status_code == 200 and body.get("code") == 0 and data.get("total") == 0 and data.get("items") == [],
                f"status={resp.status_code} total={data.get('total')} items={data.get('items')}",
            )

        # ---- ⑦ 分页在区域范围内生效 ----
        p1_resp, p1_body, p1 = _list_events(client, token_pl, {"page": 1, "size": 2})
        p2_resp, p2_body, p2 = _list_events(client, token_pl, {"page": 2, "size": 2})
        p3_resp, p3_body, p3 = _list_events(client, token_pl, {"page": 3, "size": 2})
        rec.note(
            "⑦ post-lab 分页请求与响应",
            f"- page=1&size=2：HTTP {p1_resp.status_code} total={p1.get('total')} ids={_ids(p1)}\n"
            f"- page=2&size=2：HTTP {p2_resp.status_code} total={p2.get('total')} ids={_ids(p2)}\n"
            f"- page=3&size=2：HTTP {p3_resp.status_code} total={p3.get('total')} items={p3.get('items')}",
        )
        rec.check(
            "⑦ page=1&size=2 返回 total == 4 / ids == [171, 178]；page=2 返回 [173, 181]；page=3 返回空 items",
            p1_resp.status_code == 200
            and p1.get("total") == 4
            and _ids(p1) == [171, 178]
            and p2_resp.status_code == 200
            and p2.get("total") == 4
            and _ids(p2) == [173, 181]
            and p3_resp.status_code == 200
            and p3.get("total") == 4
            and p3.get("items") == [],
            f"p1={_ids(p1)} p2={_ids(p2)} p3={p3.get('items')}",
        )

        # ---- ⑧ admin 同查询可见多个区域 ----
        resp_a, body_a, data_a = _list_events(client, token_ad, {"status": "pending"})
        items_a = data_a.get("items") or []
        a_cams = sorted({i.get("cameraId") for i in items_a})
        rec.note(
            "⑧ admin GET /events?status=pending 请求与响应摘要",
            f"- 请求：`GET {BASE}/events?status=pending`\n"
            f"- 响应：HTTP {resp_a.status_code} code={body_a.get('code')} total={data_a.get('total')}\n"
            f"- items：`{json.dumps([{'id': i.get('id'), 'cameraId': i.get('cameraId'), 'status': i.get('status')} for i in items_a], ensure_ascii=False)}`",
        )
        rec.check(
            "⑧ admin 待复核列表 total == 6、ids == [170,171,172,173,174,175]、cameraId 覆盖 {1,2,3,5,6}",
            resp_a.status_code == 200
            and body_a.get("code") == 0
            and data_a.get("total") == 6
            and _ids(data_a) == ADMIN_PENDING_IDS
            and a_cams == [1, 2, 3, 5, 6],
            f"status={resp_a.status_code} total={data_a.get('total')} ids={_ids(data_a)} cams={a_cams}",
        )
        resp_a, body_a, data_a = _list_events(client, token_ad, {})
        items_a = data_a.get("items") or []
        rec.check(
            "⑧ admin 全量列表 total == 13 且包含 cameraId != 2 的事件",
            resp_a.status_code == 200
            and body_a.get("code") == 0
            and data_a.get("total") == 13
            and any(i.get("cameraId") != 2 for i in items_a),
            f"status={resp_a.status_code} total={data_a.get('total')} cams={[i.get('cameraId') for i in items_a]}",
        )
        resp_a, body_a, data_a = _list_events(client, token_ad, {"cameraId": 1})
        rec.check(
            "⑧ admin cameraId=1 返回 total == 2、ids == [170, 177]",
            resp_a.status_code == 200
            and body_a.get("code") == 0
            and data_a.get("total") == 2
            and _ids(data_a) == [170, 177]
            and all(i.get("cameraId") == 1 for i in (data_a.get("items") or [])),
            f"status={resp_a.status_code} total={data_a.get('total')} ids={_ids(data_a)}",
        )

        # ---- ⑨ post-gate（区域 6）交叉验证 ----
        resp_g, body_g, data_g = _list_events(client, token_pg, {"status": "pending"})
        items_g = data_g.get("items") or []
        rec.note(
            "⑨ post-gate（区域 6）列表请求与响应摘要",
            f"- `GET /events?status=pending`：HTTP {resp_g.status_code} code={body_g.get('code')} "
            f"total={data_g.get('total')} items=`{json.dumps([{'id': i.get('id'), 'cameraId': i.get('cameraId'), 'eventNo': i.get('eventNo')} for i in items_g], ensure_ascii=False)}`",
        )
        rec.check(
            "⑨ post-gate 待复核列表 total == 1、ids == [174] 且每项 cameraId == 6（不含区域 2 的 171）",
            resp_g.status_code == 200
            and body_g.get("code") == 0
            and data_g.get("total") == 1
            and _ids(data_g) == AREA6_PENDING_IDS
            and all(i.get("cameraId") == 6 for i in items_g),
            f"status={resp_g.status_code} total={data_g.get('total')} ids={_ids(data_g)} "
            f"cams={[i.get('cameraId') for i in items_g]}",
        )
        resp_g, body_g, data_g = _list_events(client, token_pg, {})
        items_g = data_g.get("items") or []
        rec.check(
            "⑨ post-gate 全量列表 total == 2、ids == [174, 176] 且每项 cameraId == 6",
            resp_g.status_code == 200
            and body_g.get("code") == 0
            and data_g.get("total") == 2
            and _ids(data_g) == AREA6_ALL_IDS
            and all(i.get("cameraId") == 6 for i in items_g),
            f"status={resp_g.status_code} total={data_g.get('total')} ids={_ids(data_g)} "
            f"cams={[i.get('cameraId') for i in items_g]}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        client.close()
        if conn is not None:
            conn.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)
        print(f"REPORT={REPORT_PATH}")
        print(f"RESULT {rec.passed} PASS / {rec.failed} FAIL")
    assert rec.failed == 0, f"{rec.failed} assertion(s) failed"
