r"""TC-03-01 默认列表与筛选（API 部分）：默认待复核、按发生时间倒序、分页与各筛选条件、字段契约、岗位账号区域边界。

断言来源：openspec/specs/web-events/spec.md「事件列表页」、docs/04-接口契约.md §5、
docs/course/测试用例表.md TC-03-01、tests/CASES.md TC-03-01。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-03-01.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-03-01_{RUN_TS}.md"

EVENT_FIELDS = {
    "id", "eventNo", "cameraId", "cameraName", "regionId", "regionName",
    "eventType", "eventLabel", "eventLevel", "startTime", "endTime",
    "durationSec", "confidence", "status", "statusLabel", "snapshotUrl",
    "reviewer", "createdAt",
}
EVENT_LABEL_MAP = {
    "fire": "明火",
    "smoke": "烟雾",
    "fall": "跌倒",
    "intrusion": "禁区入侵",
    "illegal_park": "违停",
    "fire_lane": "通道占用",
}
PENDING_IDS = [170, 171, 172, 173, 174, 175]
ARCHIVED_IDS = [180, 181]
SMOKE_ALL_IDS = [171, 178, 180]
PENDING_HIGH_IDS = [170, 171, 173, 175]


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
            f"# TC-03-01 执行报告（API） {RUN_TS}",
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
    token = data.get("token")
    return resp, body, token


def _list_events(client, token, params):
    resp = client.get("/events", params=params, headers={"Authorization": f"Bearer {token}"})
    body = resp.json() if resp.content else {}
    data = body.get("data") if isinstance(body.get("data"), dict) else {}
    return resp, body, data


def _ids(data):
    return [item.get("id") for item in (data.get("items") or [])]


def test_TC_03_01_event_list_and_filters():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-03-01.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS cnt FROM event")
            event_total = cur.fetchone()["cnt"]
            cur.execute(
                "SELECT id, event_no, event_type, event_level, status, start_time "
                "FROM event WHERE status='pending' ORDER BY start_time DESC, id DESC"
            )
            pending_rows = cur.fetchall()
            cur.execute("SELECT id FROM event WHERE status='archived' ORDER BY start_time DESC, id DESC")
            archived_rows = cur.fetchall()
            cur.execute(
                "SELECT id FROM event WHERE event_type='smoke' ORDER BY start_time DESC, id DESC"
            )
            smoke_rows = cur.fetchall()
            cur.execute(
                "SELECT id FROM event WHERE status='pending' AND event_level='high' "
                "ORDER BY start_time DESC, id DESC"
            )
            pending_high_rows = cur.fetchall()
            cur.execute(
                "SELECT id, username, account_type, area_id, status, staff_id, deleted_at "
                "FROM user WHERE username IN ('admin', 'post-lab') ORDER BY id"
            )
            users = {r["username"]: r for r in cur.fetchall()}

        admin_row = users.get("admin")
        post_row = users.get("post-lab")
        pending_ids_db = [r["id"] for r in pending_rows]
        rec.note(
            "前置：事件分布与账号基线",
            f"- event 总数：{event_total}\n"
            f"- pending（start_time 倒序）：`{json.dumps(pending_rows, ensure_ascii=False, default=str)}`\n"
            f"- archived id：`{[r['id'] for r in archived_rows]}`\n"
            f"- smoke 全部 id：`{[r['id'] for r in smoke_rows]}`\n"
            f"- pending+high id：`{[r['id'] for r in pending_high_rows]}`\n"
            f"- user(admin)：`{json.dumps(admin_row, ensure_ascii=False, default=str)}`\n"
            f"- user(post-lab)：`{json.dumps(post_row, ensure_ascii=False, default=str)}`",
        )
        rec.check(
            "前置：event 共 13 条且 pending 6 条（id 倒序 [170,171,172,173,174,175]）",
            event_total == 13 and pending_ids_db == PENDING_IDS,
            f"event_total={event_total} pending_ids={pending_ids_db}",
        )
        rec.check(
            "前置：status='archived' 2 条（[180,181]）、smoke 3 条（[171,178,180]）、pending+high 4 条（[170,171,173,175]）",
            [r["id"] for r in archived_rows] == ARCHIVED_IDS
            and [r["id"] for r in smoke_rows] == SMOKE_ALL_IDS
            and [r["id"] for r in pending_high_rows] == PENDING_HIGH_IDS,
            f"archived={[r['id'] for r in archived_rows]} smoke={[r['id'] for r in smoke_rows]} "
            f"pending_high={[r['id'] for r in pending_high_rows]}",
        )
        rec.check(
            "前置：admin 与 post-lab 账号启用（admin 个人账号 id=1，post-lab 岗位账号 id=3 area_id=2）",
            admin_row is not None
            and admin_row["id"] == 1
            and admin_row["status"] == 1
            and admin_row["account_type"] == "personal"
            and admin_row["deleted_at"] is None
            and post_row is not None
            and post_row["id"] == 3
            and post_row["account_type"] == "post"
            and post_row["area_id"] == 2
            and post_row["status"] == 1
            and post_row["deleted_at"] is None,
            f"admin={admin_row} post_lab={post_row}",
        )

        # ---- 登录 admin ----
        login_resp, login_body, token = _login(client, "admin", "Admin@123")
        rec.note(
            "admin 登录",
            f"- 请求：`POST {BASE}/auth/login` body=`{{\"username\":\"admin\",\"password\":\"***\"}}`\n"
            f"- 响应：HTTP {login_resp.status_code} code={login_body.get('code')} "
            f"token_len={len(token) if isinstance(token, str) else 0}",
        )
        rec.check(
            "admin 登录 HTTP 200 / code == 0 / token 非空",
            login_resp.status_code == 200
            and login_body.get("code") == 0
            and isinstance(token, str)
            and len(token) > 0,
            f"status={login_resp.status_code} body={login_resp.text[:400]}",
        )

        # ---- ① 默认列表 ----
        params = {"status": "pending", "page": 1, "size": 20}
        resp, body, data = _list_events(client, token, params)
        items = data.get("items") or []
        rec.note(
            "① 默认待复核列表请求与响应摘要",
            f"- 请求：`GET {BASE}/events?status=pending&page=1&size=20`\n"
            f"- 响应：HTTP {resp.status_code} code={body.get('code')} total={data.get('total')} "
            f"page={data.get('page')} size={data.get('size')} items={len(items)}\n"
            f"- 首项：`{json.dumps(items[0] if items else None, ensure_ascii=False)}`\n"
            f"- id/startTime：`{[(i.get('id'), i.get('startTime')) for i in items]}`",
        )
        rec.check(
            "① GET /events?status=pending&page=1&size=20 返回 HTTP 200",
            resp.status_code == 200,
            f"status={resp.status_code} body={resp.text[:400]}",
        )
        rec.check(
            "① code == 0 且 message == 'ok'",
            body.get("code") == 0 and body.get("message") == "ok",
            f"code={body.get('code')} message={body.get('message')!r}",
        )
        rec.check(
            "① data 含 items/total/page/size 四键",
            all(k in data for k in ("items", "total", "page", "size")),
            f"keys={sorted(data.keys())}",
        )
        rec.check(
            "① total == 6、page == 1、size == 20",
            data.get("total") == 6 and data.get("page") == 1 and data.get("size") == 20,
            f"total={data.get('total')} page={data.get('page')} size={data.get('size')}",
        )
        rec.check(
            "① items 长度 6 且 id 顺序为 [170,171,172,173,174,175]",
            len(items) == 6 and _ids(data) == PENDING_IDS,
            f"len={len(items)} ids={_ids(data)}",
        )
        rec.check(
            "① 6 项 status 均为 pending 且 statusLabel 均为 待复核",
            all(i.get("status") == "pending" and i.get("statusLabel") == "待复核" for i in items),
            f"statuses={[(i.get('status'), i.get('statusLabel')) for i in items]}",
        )
        start_times = [datetime.fromisoformat(i["startTime"]) for i in items]
        rec.check(
            "① items[*].startTime 严格递减（按发生时间倒序）",
            all(start_times[k] > start_times[k + 1] for k in range(len(start_times) - 1)),
            f"startTimes={[i.get('startTime') for i in items]}",
        )

        # ---- ② 字段契约 ----
        rec.check(
            "② 每项恰好含 18 个契约字段",
            all(set(i.keys()) == EVENT_FIELDS for i in items),
            f"field_sets={[sorted(i.keys()) for i in items[:1]]} "
            f"extra={[sorted(set(i.keys()) - EVENT_FIELDS) for i in items[:1]]} "
            f"missing={[sorted(EVENT_FIELDS - set(i.keys())) for i in items[:1]]}",
        )
        rec.check(
            "② 默认列表项不含 disposalResult",
            all("disposalResult" not in i for i in items),
            f"has_disposalResult={any('disposalResult' in i for i in items)}",
        )
        rec.check(
            "② eventLabel 与 eventType 映射一致（中文类型名）",
            all(EVENT_LABEL_MAP.get(i.get("eventType")) == i.get("eventLabel") for i in items),
            f"pairs={[(i.get('eventType'), i.get('eventLabel')) for i in items]}",
        )
        rec.check(
            "② eventLevel ∈ {high, mid, low}",
            all(i.get("eventLevel") in {"high", "mid", "low"} for i in items),
            f"levels={[i.get('eventLevel') for i in items]}",
        )
        time_ok = True
        for i in items:
            for key in ("startTime", "endTime", "createdAt"):
                val = i.get(key)
                if not isinstance(val, str) or not val.endswith("+08:00"):
                    time_ok = False
                    break
                try:
                    dt = datetime.fromisoformat(val)
                    if dt.tzinfo is None:
                        time_ok = False
                except ValueError:
                    time_ok = False
            if not time_ok:
                break
            if datetime.fromisoformat(i["endTime"]) < datetime.fromisoformat(i["startTime"]):
                time_ok = False
                break
        rec.check(
            "② startTime/endTime/createdAt 为带 +08:00 的 ISO 时间且 endTime >= startTime",
            time_ok,
            f"times={[(i.get('startTime'), i.get('endTime'), i.get('createdAt')) for i in items[:2]]}",
        )
        rec.check(
            "② confidence ∈ [0,1]、durationSec 为正整数、snapshotUrl 以 /static/ 开头、reviewer 为 null",
            all(
                isinstance(i.get("confidence"), (int, float))
                and 0 <= i["confidence"] <= 1
                and isinstance(i.get("durationSec"), int)
                and i["durationSec"] > 0
                and isinstance(i.get("snapshotUrl"), str)
                and i["snapshotUrl"].startswith("/static/")
                and i.get("reviewer") is None
                for i in items
            ),
            f"sample={[(i.get('confidence'), i.get('durationSec'), i.get('snapshotUrl'), i.get('reviewer')) for i in items[:2]]}",
        )
        first = items[0] if items else {}
        rec.check(
            "② 首项精确值：id=170 / eventNo=AL-20261216-9001 / cameraName=第三教学楼 3F 走廊东 / regionId=null / durationSec=12 / confidence=0.823",
            first.get("id") == 170
            and first.get("eventNo") == "AL-20261216-9001"
            and first.get("cameraName") == "第三教学楼 3F 走廊东"
            and first.get("regionId") is None
            and first.get("durationSec") == 12
            and first.get("confidence") == 0.823,
            f"first={json.dumps(first, ensure_ascii=False)}",
        )

        # ---- ③ 分页 ----
        resp_def, body_def, data_def = _list_events(client, token, {"status": "pending"})
        rec.note(
            "③ 分页请求响应摘要",
            f"- 不带 size：HTTP {resp_def.status_code} size={data_def.get('size')} total={data_def.get('total')}\n"
            f"- 带 size=200：{'见下'}",
        )
        rec.check(
            "③ 不传 size 时返回 size == 20",
            resp_def.status_code == 200 and data_def.get("size") == 20,
            f"status={resp_def.status_code} size={data_def.get('size')}",
        )
        resp_big, body_big, data_big = _list_events(client, token, {"status": "pending", "page": 1, "size": 200})
        rec.check(
            "③ size=200 超过上限按 100 处理（size == 100，items 仍 6 条）",
            resp_big.status_code == 200
            and data_big.get("size") == 100
            and len(data_big.get("items") or []) == 6,
            f"status={resp_big.status_code} size={data_big.get('size')} "
            f"items={len(data_big.get('items') or [])}",
        )
        resp_p2, body_p2, data_p2 = _list_events(client, token, {"status": "pending", "page": 2, "size": 2})
        rec.note(
            "③ 翻页响应",
            f"- page=2&size=2：total={data_p2.get('total')} page={data_p2.get('page')} "
            f"size={data_p2.get('size')} ids={_ids(data_p2)}",
        )
        rec.check(
            "③ page=2&size=2 返回 total=6 / page=2 / size=2 / id=[172,173]",
            resp_p2.status_code == 200
            and data_p2.get("total") == 6
            and data_p2.get("page") == 2
            and data_p2.get("size") == 2
            and _ids(data_p2) == [172, 173],
            f"data={json.dumps(data_p2, ensure_ascii=False)[:400]}",
        )
        resp_p3, _, data_p3 = _list_events(client, token, {"status": "pending", "page": 3, "size": 2})
        rec.check(
            "③ page=3&size=2 返回 id=[174,175]",
            resp_p3.status_code == 200 and _ids(data_p3) == [174, 175],
            f"status={resp_p3.status_code} ids={_ids(data_p3)}",
        )
        resp_p99, _, data_p99 = _list_events(client, token, {"status": "pending", "page": 99, "size": 20})
        rec.check(
            "③ page=99 返回 items=[] 且 total=6",
            resp_p99.status_code == 200 and (data_p99.get("items") or []) == [] and data_p99.get("total") == 6,
            f"status={resp_p99.status_code} total={data_p99.get('total')} "
            f"items={data_p99.get('items')}",
        )

        # ---- ④ 状态筛选 ----
        resp_a, _, data_a = _list_events(client, token, {"status": "archived", "page": 1, "size": 20})
        a_items = data_a.get("items") or []
        rec.note(
            "④ 状态筛选",
            f"- status=archived：total={data_a.get('total')} ids={_ids(data_a)} "
            f"status={[i.get('status') for i in a_items]} labels={[i.get('statusLabel') for i in a_items]}",
        )
        rec.check(
            "④ status=archived 返回 total=2 / id=[180,181] / status 均为 archived / statusLabel 均为 已归档",
            resp_a.status_code == 200
            and data_a.get("total") == 2
            and _ids(data_a) == ARCHIVED_IDS
            and all(i.get("status") == "archived" and i.get("statusLabel") == "已归档" for i in a_items),
            f"data={json.dumps(data_a, ensure_ascii=False)[:500]}",
        )

        # ---- ⑤ 类型筛选 ----
        resp_ts, _, data_ts = _list_events(
            client, token, {"status": "pending", "eventType": "smoke", "page": 1, "size": 20}
        )
        ts_items = data_ts.get("items") or []
        rec.check(
            "⑤ status=pending&eventType=smoke 返回 total=1 / id=[171] / 均为 smoke",
            resp_ts.status_code == 200
            and data_ts.get("total") == 1
            and _ids(data_ts) == [171]
            and all(i.get("eventType") == "smoke" for i in ts_items),
            f"total={data_ts.get('total')} ids={_ids(data_ts)} types={[i.get('eventType') for i in ts_items]}",
        )
        resp_ta, _, data_ta = _list_events(client, token, {"eventType": "smoke", "page": 1, "size": 20})
        ta_items = data_ta.get("items") or []
        rec.note(
            "⑤ 类型筛选（不带 status）",
            f"- eventType=smoke：total={data_ta.get('total')} ids={_ids(data_ta)}",
        )
        rec.check(
            "⑤ 不带 status 的 eventType=smoke 返回 total=3 / id=[171,178,180] / 均为 smoke",
            resp_ta.status_code == 200
            and data_ta.get("total") == 3
            and _ids(data_ta) == SMOKE_ALL_IDS
            and all(i.get("eventType") == "smoke" for i in ta_items),
            f"total={data_ta.get('total')} ids={_ids(data_ta)} types={[i.get('eventType') for i in ta_items]}",
        )

        # ---- ⑥ 等级筛选 ----
        resp_lv, _, data_lv = _list_events(
            client, token, {"status": "pending", "level": "high", "page": 1, "size": 20}
        )
        lv_items = data_lv.get("items") or []
        rec.note(
            "⑥ 等级筛选",
            f"- status=pending&level=high：total={data_lv.get('total')} ids={_ids(data_lv)}",
        )
        rec.check(
            "⑥ status=pending&level=high 返回 total=4 / id=[170,171,173,175] / 均为 high",
            resp_lv.status_code == 200
            and data_lv.get("total") == 4
            and _ids(data_lv) == PENDING_HIGH_IDS
            and all(i.get("eventLevel") == "high" for i in lv_items),
            f"total={data_lv.get('total')} ids={_ids(data_lv)} levels={[i.get('eventLevel') for i in lv_items]}",
        )

        # ---- ⑦ 摄像头筛选 ----
        resp_cam, _, data_cam = _list_events(
            client, token, {"status": "pending", "cameraId": 2, "page": 1, "size": 20}
        )
        cam_items = data_cam.get("items") or []
        rec.note(
            "⑦ 摄像头筛选",
            f"- status=pending&cameraId=2：total={data_cam.get('total')} ids={_ids(data_cam)}",
        )
        rec.check(
            "⑦ status=pending&cameraId=2 返回 total=2 / id=[171,173] / 均为 cameraId=2",
            resp_cam.status_code == 200
            and data_cam.get("total") == 2
            and _ids(data_cam) == [171, 173]
            and all(i.get("cameraId") == 2 for i in cam_items),
            f"total={data_cam.get('total')} ids={_ids(data_cam)} cams={[i.get('cameraId') for i in cam_items]}",
        )

        # ---- ⑧ 时间筛选 ----
        start_time = "2026-12-16T15:30:00+08:00"
        end_time = "2026-12-16T15:50:00+08:00"
        resp_tm, _, data_tm = _list_events(
            client,
            token,
            {"status": "pending", "startTime": start_time, "endTime": end_time, "page": 1, "size": 20},
        )
        tm_items = data_tm.get("items") or []
        st_dt = datetime.fromisoformat(start_time)
        et_dt = datetime.fromisoformat(end_time)
        rec.note(
            "⑧ 时间范围筛选",
            f"- status=pending&startTime={start_time}&endTime={end_time}："
            f"total={data_tm.get('total')} ids={_ids(data_tm)}",
        )
        rec.check(
            "⑧ 时间范围筛选返回 total=3 / id=[171,172,173] / 每项 startTime 在区间内",
            resp_tm.status_code == 200
            and data_tm.get("total") == 3
            and _ids(data_tm) == [171, 172, 173]
            and all(st_dt <= datetime.fromisoformat(i["startTime"]) <= et_dt for i in tm_items),
            f"total={data_tm.get('total')} ids={_ids(data_tm)} "
            f"times={[i.get('startTime') for i in tm_items]}",
        )

        # ---- ⑨ 关键字筛选 ----
        resp_kw1, _, data_kw1 = _list_events(
            client, token, {"status": "pending", "keyword": "实验楼", "page": 1, "size": 20}
        )
        rec.note(
            "⑨ 关键字筛选",
            f"- keyword=实验楼：total={data_kw1.get('total')} ids={_ids(data_kw1)}\n"
            f"- keyword=AL-20261216-9002：见断言\n- keyword=不存在的关键字：见断言",
        )
        rec.check(
            "⑨ keyword=实验楼（匹配摄像头名称）返回 total=2 / id=[171,173]",
            resp_kw1.status_code == 200 and data_kw1.get("total") == 2 and _ids(data_kw1) == [171, 173],
            f"total={data_kw1.get('total')} ids={_ids(data_kw1)}",
        )
        resp_kw2, _, data_kw2 = _list_events(
            client, token, {"status": "pending", "keyword": "AL-20261216-9002", "page": 1, "size": 20}
        )
        rec.check(
            "⑨ keyword=AL-20261216-9002（匹配事件编号）返回 total=1 / id=[171]",
            resp_kw2.status_code == 200 and data_kw2.get("total") == 1 and _ids(data_kw2) == [171],
            f"total={data_kw2.get('total')} ids={_ids(data_kw2)}",
        )
        resp_kw3, _, data_kw3 = _list_events(
            client, token, {"status": "pending", "keyword": "不存在的关键字", "page": 1, "size": 20}
        )
        rec.check(
            "⑨ keyword=不存在的关键字 返回 total=0 / items=[]",
            resp_kw3.status_code == 200
            and data_kw3.get("total") == 0
            and (data_kw3.get("items") or []) == [],
            f"total={data_kw3.get('total')} items={data_kw3.get('items')}",
        )

        # ---- ⑩ 岗位账号区域边界 ----
        post_login_resp, post_login_body, post_token = _login(client, "post-lab", "Post@123")
        rec.note(
            "⑩ 岗位账号登录",
            f"- post-lab 登录：HTTP {post_login_resp.status_code} code={post_login_body.get('code')} "
            f"accountType={(post_login_body.get('data') or {}).get('user', {}).get('accountType')} "
            f"areaId={(post_login_body.get('data') or {}).get('user', {}).get('areaId')}",
        )
        rec.check(
            "⑩ post-lab 登录 HTTP 200 / code == 0 / token 非空",
            post_login_resp.status_code == 200
            and post_login_body.get("code") == 0
            and isinstance(post_token, str)
            and len(post_token) > 0,
            f"status={post_login_resp.status_code} body={post_login_resp.text[:400]}",
        )
        resp_pp, _, data_pp = _list_events(
            client, post_token, {"status": "pending", "page": 1, "size": 20}
        )
        rec.note(
            "⑩ 岗位账号列表范围",
            f"- post-lab status=pending：total={data_pp.get('total')} ids={_ids(data_pp)} "
            f"cams={[i.get('cameraId') for i in data_pp.get('items') or []]}",
        )
        rec.check(
            "⑩ post-lab GET /events?status=pending 返回 HTTP 200 / code == 0 / id=[171,173]",
            resp_pp.status_code == 200
            and resp_pp.json().get("code") == 0
            and _ids(data_pp) == [171, 173],
            f"status={resp_pp.status_code} total={data_pp.get('total')} ids={_ids(data_pp)}",
        )
        resp_pa, _, data_pa = _list_events(client, post_token, {"page": 1, "size": 20})
        pa_items = data_pa.get("items") or []
        rec.note(
            "⑩ 岗位账号不传 status",
            f"- post-lab 全部：total={data_pa.get('total')} ids={_ids(data_pa)} "
            f"cams={[i.get('cameraId') for i in pa_items]}",
        )
        rec.check(
            "⑩ post-lab GET /events（不传 status）返回 total=4 / id=[171,178,173,181] / 每项 cameraId == 2",
            resp_pa.status_code == 200
            and data_pa.get("total") == 4
            and _ids(data_pa) == [171, 178, 173, 181]
            and all(i.get("cameraId") == 2 for i in pa_items),
            f"total={data_pa.get('total')} ids={_ids(data_pa)} "
            f"cams={[i.get('cameraId') for i in pa_items]}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-03-01(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
