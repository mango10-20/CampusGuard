r"""TC-03-02 查看详情（API 部分）：详情字段契约、截图/媒体证据链接可访问、复核记录与时间线、
不存在事件 40401 与岗位账号跨区域 40301。

断言来源：openspec/specs/web-events/spec.md「事件详情页」及三个 Scenario、
docs/04-接口契约.md §5、docs/course/测试用例表.md TC-03-02、tests/CASES.md TC-03-02。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests/api/test_TC-03-02.py -q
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
STATIC_BASE = "http://127.0.0.1:8000"
REPORT_DIR = ROOT / "tests" / "reports"
RUN_TS = datetime.now().strftime("%Y%m%d_%H%M%S")
REPORT_PATH = REPORT_DIR / f"run_TC-03-02_{RUN_TS}.md"

LIST_FIELDS = {
    "id", "eventNo", "cameraId", "cameraName", "regionId", "regionName",
    "eventType", "eventLabel", "eventLevel", "startTime", "endTime",
    "durationSec", "confidence", "status", "statusLabel", "snapshotUrl",
    "reviewer", "createdAt",
}
DETAIL_FIELDS = LIST_FIELDS | {"targetId", "ruleId", "modelVersionId", "media", "reviews"}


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
            f"# TC-03-02 执行报告（API） {RUN_TS}",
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
    return resp, body, data.get("token")


def _get(client, path, token):
    resp = client.get(path, headers={"Authorization": f"Bearer {token}"})
    body = resp.json() if resp.content else {}
    return resp, body, (body.get("data") if isinstance(body.get("data"), dict) else {})


def _is_iso_tz(val):
    if not isinstance(val, str) or not val.endswith("+08:00"):
        return False
    try:
        return datetime.fromisoformat(val).tzinfo is not None
    except ValueError:
        return False


def _static_get(url_path):
    with httpx.Client(base_url=STATIC_BASE, timeout=15.0) as raw:
        r = raw.get(url_path)
        return r


def test_TC_03_02_event_detail():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-03-02.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, username, account_type, area_id, status, staff_id, deleted_at "
                "FROM user WHERE username IN ('admin', 'post-lab') ORDER BY id"
            )
            users = {r["username"]: r for r in cur.fetchall()}
            cur.execute(
                "SELECT e.id, e.event_no, e.event_type, e.event_level, e.status, e.camera_id, "
                "c.code AS camera_code, c.name AS camera_name, c.area_id, a.name AS area_name "
                "FROM event e JOIN camera c ON c.id=e.camera_id LEFT JOIN area a ON a.id=c.area_id "
                "WHERE e.id IN (170, 171, 181) ORDER BY e.id"
            )
            events = {r["id"]: r for r in cur.fetchall()}
            cur.execute(
                "SELECT id, event_id, media_type, path, offset_sec, file_size "
                "FROM event_media WHERE event_id IN (170, 181) ORDER BY offset_sec, id"
            )
            media_rows = cur.fetchall()
            cur.execute(
                "SELECT id, event_id, review_type, result, note, reviewer_id, staff_id, reviewed_at "
                "FROM event_review WHERE event_id IN (170, 181) ORDER BY reviewed_at DESC, id DESC"
            )
            review_rows = cur.fetchall()
            cur.execute(
                "SELECT COALESCE(MAX(id),0) AS max_log FROM system_log;"
            )
            max_log_before = cur.fetchone()["max_log"]

        admin_row = users.get("admin")
        post_row = users.get("post-lab")
        e170 = events.get(170)
        e171 = events.get(171)
        e181 = events.get(181)
        rec.note(
            "前置：账号、事件与证据基线",
            f"- user(admin)：`{json.dumps(admin_row, ensure_ascii=False, default=str)}`\n"
            f"- user(post-lab)：`{json.dumps(post_row, ensure_ascii=False, default=str)}`\n"
            f"- event(170)：`{json.dumps(e170, ensure_ascii=False, default=str)}`\n"
            f"- event(171)：`{json.dumps(e171, ensure_ascii=False, default=str)}`\n"
            f"- event(181)：`{json.dumps(e181, ensure_ascii=False, default=str)}`\n"
            f"- event_media(170,181)：`{json.dumps(media_rows, ensure_ascii=False, default=str)}`\n"
            f"- event_review(170,181)：`{json.dumps(review_rows, ensure_ascii=False, default=str)}`",
        )
        rec.check(
            "前置：admin（id=1，personal）与 post-lab（id=3，post，area_id=2）启用",
            admin_row is not None
            and admin_row["id"] == 1
            and admin_row["status"] == 1
            and admin_row["account_type"] == "personal"
            and post_row is not None
            and post_row["id"] == 3
            and post_row["status"] == 1
            and post_row["account_type"] == "post"
            and post_row["area_id"] == 2,
            f"admin={admin_row} post_lab={post_row}",
        )
        rec.check(
            "前置：事件 170 为 pending / CAM-01 区域 1、事件 171 为 pending / CAM-02 区域 2、事件 181 为 archived / CAM-02 区域 2",
            e170 is not None
            and e170["status"] == "pending"
            and e170["camera_code"] == "CAM-01"
            and e170["area_name"] == "教学楼"
            and e171 is not None
            and e171["status"] == "pending"
            and e171["camera_code"] == "CAM-02"
            and e171["area_name"] == "实验楼"
            and e181 is not None
            and e181["status"] == "archived"
            and e181["camera_code"] == "CAM-02"
            and e181["area_name"] == "实验楼",
            f"e170={e170} e171={e171} e181={e181}",
        )
        rec.check(
            "前置：事件 170 媒体 0 行 / 复核 0 行；事件 181 媒体 1 行（id=47 snapshot offset_sec=0）/ 复核 2 行（id=110,111）",
            [m for m in media_rows if m["event_id"] == 170] == []
            and [r for r in review_rows if r["event_id"] == 170] == []
            and len([m for m in media_rows if m["event_id"] == 181]) == 1
            and [m for m in media_rows if m["event_id"] == 181][0]["id"] == 47
            and [m for m in media_rows if m["event_id"] == 181][0]["media_type"] == "snapshot"
            and [m for m in media_rows if m["event_id"] == 181][0]["offset_sec"] == 0
            and len([r for r in review_rows if r["event_id"] == 181]) == 2
            and [r["id"] for r in review_rows if r["event_id"] == 181] == [111, 110],
            f"media={media_rows} reviews={review_rows}",
        )

        # ---- 登录 ----
        login_resp, login_body, token = _login(client, "admin", "Admin@123")
        rec.check(
            "admin 登录 HTTP 200 / code == 0 / token 非空",
            login_resp.status_code == 200
            and login_body.get("code") == 0
            and isinstance(token, str)
            and len(token) > 0,
            f"status={login_resp.status_code} body={login_resp.text[:300]}",
        )
        login_pa, login_pa_body, token_pa = _login(client, "post-lab", "Post@123")
        rec.check(
            "post-lab 登录 HTTP 200 / code == 0 / token 非空",
            login_pa.status_code == 200
            and login_pa_body.get("code") == 0
            and isinstance(token_pa, str)
            and len(token_pa) > 0,
            f"status={login_pa.status_code} body={login_pa.text[:300]}",
        )

        # ---- ① 事件 170 详情 ----
        resp_170, body_170, data_170 = _get(client, "/events/170", token)
        rec.note(
            "① 事件 170 详情响应",
            f"- 请求：`GET {BASE}/events/170`\n"
            f"- 响应：HTTP {resp_170.status_code}\n"
            f"```json\n{json.dumps(body_170, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "① GET /events/170 返回 HTTP 200 / code == 0 / message == 'ok'",
            resp_170.status_code == 200 and body_170.get("code") == 0 and body_170.get("message") == "ok",
            f"status={resp_170.status_code} body={resp_170.text[:400]}",
        )
        rec.check(
            "① data 恰好含 23 个详情字段（列表 18 字段 + targetId/ruleId/modelVersionId/media/reviews）",
            set(data_170.keys()) == DETAIL_FIELDS,
            f"extra={sorted(set(data_170.keys()) - DETAIL_FIELDS)} "
            f"missing={sorted(DETAIL_FIELDS - set(data_170.keys()))}",
        )
        rec.check(
            "① 事件 170 基础字段：id=170 / eventNo=AL-20261216-9001 / cameraId=1 / cameraName=第三教学楼 3F 走廊东 / fire→明火 / high / pending→待复核",
            data_170.get("id") == 170
            and data_170.get("eventNo") == "AL-20261216-9001"
            and data_170.get("cameraId") == 1
            and data_170.get("cameraName") == "第三教学楼 3F 走廊东"
            and data_170.get("eventType") == "fire"
            and data_170.get("eventLabel") == "明火"
            and data_170.get("eventLevel") == "high"
            and data_170.get("status") == "pending"
            and data_170.get("statusLabel") == "待复核",
            f"data={json.dumps({k: data_170.get(k) for k in ('id','eventNo','cameraId','cameraName','eventType','eventLabel','eventLevel','status','statusLabel')}, ensure_ascii=False)}",
        )
        rec.check(
            "① 事件 170 时间与检测字段：startTime=2026-12-16T15:53:14+08:00 / endTime=2026-12-16T15:53:26+08:00 / durationSec=12 / confidence=0.823",
            data_170.get("startTime") == "2026-12-16T15:53:14+08:00"
            and data_170.get("endTime") == "2026-12-16T15:53:26+08:00"
            and data_170.get("durationSec") == 12
            and data_170.get("confidence") == 0.823
            and _is_iso_tz(data_170.get("createdAt")),
            f"times={data_170.get('startTime')}/{data_170.get('endTime')}/{data_170.get('createdAt')} "
            f"durationSec={data_170.get('durationSec')} confidence={data_170.get('confidence')}",
        )
        rec.check(
            "① 事件 170 截图与关联字段：snapshotUrl=/static/snapshots/AL-20261216-9001.svg / reviewer=null / ruleId=1 / modelVersionId=2 / targetId=null",
            data_170.get("snapshotUrl") == "/static/snapshots/AL-20261216-9001.svg"
            and data_170.get("reviewer") is None
            and data_170.get("ruleId") == 1
            and data_170.get("modelVersionId") == 2
            and data_170.get("targetId") is None,
            f"snapshotUrl={data_170.get('snapshotUrl')} reviewer={data_170.get('reviewer')} "
            f"ruleId={data_170.get('ruleId')} modelVersionId={data_170.get('modelVersionId')} targetId={data_170.get('targetId')}",
        )
        rec.check(
            "① 事件 170 media == [] 且 reviews == []",
            data_170.get("media") == [] and data_170.get("reviews") == [],
            f"media={data_170.get('media')} reviews={data_170.get('reviews')}",
        )

        # ---- ② 事件 170 截图证据可访问 ----
        shot_170 = _static_get(data_170.get("snapshotUrl") or "/static/snapshots/AL-20261216-9001.svg")
        rec.note(
            "② 事件 170 截图访问",
            f"- 请求：`GET {STATIC_BASE}{data_170.get('snapshotUrl')}`\n"
            f"- 响应：HTTP {shot_170.status_code} Content-Type={shot_170.headers.get('content-type')} "
            f"bytes={len(shot_170.content)}",
        )
        rec.check(
            "② GET /static/snapshots/AL-20261216-9001.svg 返回 HTTP 200 / Content-Type 含 image/svg+xml / 内容非空",
            shot_170.status_code == 200
            and "image/svg+xml" in (shot_170.headers.get("content-type") or "")
            and len(shot_170.content) > 0,
            f"status={shot_170.status_code} type={shot_170.headers.get('content-type')} bytes={len(shot_170.content)}",
        )

        # ---- ③ 事件 170 时间线为空 ----
        resp_tl170, body_tl170, data_tl170 = _get(client, "/events/170/timeline", token)
        rec.note(
            "③ 事件 170 时间线响应",
            f"- 请求：`GET {BASE}/events/170/timeline`\n"
            f"- 响应：HTTP {resp_tl170.status_code} `{json.dumps(body_tl170, ensure_ascii=False)}`",
        )
        rec.check(
            "③ GET /events/170/timeline 返回 HTTP 200 / code == 0 / data.items == []",
            resp_tl170.status_code == 200
            and body_tl170.get("code") == 0
            and data_tl170.get("items") == [],
            f"status={resp_tl170.status_code} body={resp_tl170.text[:400]}",
        )

        # ---- ④ 事件 181 详情：媒体证据与复核记录 ----
        resp_181, body_181, data_181 = _get(client, "/events/181", token)
        rec.note(
            "④ 事件 181 详情响应",
            f"- 请求：`GET {BASE}/events/181`\n"
            f"- 响应：HTTP {resp_181.status_code}\n"
            f"```json\n{json.dumps(body_181, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "④ GET /events/181 返回 HTTP 200 / code == 0 且基础字段 id=181 / eventNo=AL-20261216-9201 / 实验楼 B204 化学实验室 / 明火 / archived→已归档 / reviewer=王强",
            resp_181.status_code == 200
            and body_181.get("code") == 0
            and data_181.get("id") == 181
            and data_181.get("eventNo") == "AL-20261216-9201"
            and data_181.get("cameraName") == "实验楼 B204 化学实验室"
            and data_181.get("eventLabel") == "明火"
            and data_181.get("status") == "archived"
            and data_181.get("statusLabel") == "已归档"
            and data_181.get("reviewer") == "王强",
            f"data={json.dumps({k: data_181.get(k) for k in ('id','eventNo','cameraName','eventLabel','status','statusLabel','reviewer')}, ensure_ascii=False)}",
        )
        media_181 = data_181.get("media") or []
        rec.check(
            "④ 事件 181 media 长度 1，元素 id=47 / mediaType=snapshot / path=snapshots/AL-20261216-9201.svg / url=/static/snapshots/AL-20261216-9201.svg / offsetSec=0 / fileSize=null",
            len(media_181) == 1
            and media_181[0].get("id") == 47
            and media_181[0].get("mediaType") == "snapshot"
            and media_181[0].get("path") == "snapshots/AL-20261216-9201.svg"
            and media_181[0].get("url") == "/static/snapshots/AL-20261216-9201.svg"
            and media_181[0].get("offsetSec") == 0
            and media_181[0].get("fileSize") is None,
            f"media={json.dumps(media_181, ensure_ascii=False)}",
        )
        offsets = [m.get("offsetSec") for m in media_181]
        rec.check(
            "④ 事件 181 media 按 offsetSec 升序",
            offsets == sorted(offsets),
            f"offsets={offsets}",
        )
        reviews_181 = data_181.get("reviews") or []
        rec.check(
            "④ 事件 181 reviews 长度 2 且按 reviewedAt 倒序 id 为 [111, 110]",
            len(reviews_181) == 2 and [r.get("id") for r in reviews_181] == [111, 110],
            f"review_ids={[r.get('id') for r in reviews_181]} "
            f"times={[r.get('reviewedAt') for r in reviews_181]}",
        )
        if len(reviews_181) == 2:
            first_review, second_review = reviews_181[0], reviews_181[1]
        else:
            first_review, second_review = {}, {}
        rec.check(
            "④ 首条复核为 recheck/pass/note=现场处置到位，同意归档/reviewerId=1/reviewerName=张伟/staffId=1/staffName=王强",
            first_review.get("reviewType") == "recheck"
            and first_review.get("result") == "pass"
            and first_review.get("note") == "现场处置到位，同意归档"
            and first_review.get("reviewerId") == 1
            and first_review.get("reviewerName") == "张伟"
            and first_review.get("staffId") == 1
            and first_review.get("staffName") == "王强",
            f"first={json.dumps(first_review, ensure_ascii=False)}",
        )
        rec.check(
            "④ 次条复核为 initial/valid",
            second_review.get("reviewType") == "initial"
            and second_review.get("result") == "valid",
            f"second={json.dumps(second_review, ensure_ascii=False)}",
        )
        rt_list = [datetime.fromisoformat(r["reviewedAt"]) for r in reviews_181]
        rec.check(
            "④ reviews[*].reviewedAt 为带时区 ISO 且按时间倒序",
            all(_is_iso_tz(r.get("reviewedAt")) for r in reviews_181)
            and all(rt_list[k] > rt_list[k + 1] for k in range(len(rt_list) - 1)),
            f"reviewedAt={[r.get('reviewedAt') for r in reviews_181]}",
        )

        # ---- ⑤ 事件 181 媒体证据链接可访问 ----
        media_url = media_181[0].get("url") if media_181 else "/static/snapshots/AL-20261216-9201.svg"
        media_resp = _static_get(media_url)
        rec.note(
            "⑤ 事件 181 媒体证据链接访问",
            f"- 请求：`GET {STATIC_BASE}{media_url}`\n"
            f"- 响应：HTTP {media_resp.status_code} Content-Type={media_resp.headers.get('content-type')} "
            f"bytes={len(media_resp.content)}",
        )
        rec.check(
            "⑤ GET /static/snapshots/AL-20261216-9201.svg 返回 HTTP 200 / Content-Type 含 image/svg+xml / 内容非空",
            media_resp.status_code == 200
            and "image/svg+xml" in (media_resp.headers.get("content-type") or "")
            and len(media_resp.content) > 0,
            f"status={media_resp.status_code} type={media_resp.headers.get('content-type')} bytes={len(media_resp.content)}",
        )

        # ---- ⑥ 事件 181 时间线 ----
        resp_tl181, body_tl181, data_tl181 = _get(client, "/events/181/timeline", token)
        items_tl = data_tl181.get("items") or []
        rec.note(
            "⑥ 事件 181 时间线响应",
            f"- 请求：`GET {BASE}/events/181/timeline`\n"
            f"- 响应：HTTP {resp_tl181.status_code}\n"
            f"```json\n{json.dumps(body_tl181, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "⑥ GET /events/181/timeline 返回 HTTP 200 / code == 0 / items 长度 4",
            resp_tl181.status_code == 200
            and body_tl181.get("code") == 0
            and len(items_tl) == 4,
            f"status={resp_tl181.status_code} len={len(items_tl)} body={resp_tl181.text[:400]}",
        )
        rec.check(
            "⑥ 时间线每项含 time/type/title/content 四键",
            all(set(i.keys()) == {"time", "type", "title", "content"} for i in items_tl),
            f"keys={[sorted(i.keys()) for i in items_tl]}",
        )
        tl_times = [datetime.fromisoformat(i["time"]) for i in items_tl if _is_iso_tz(i.get("time"))]
        rec.check(
            "⑥ 时间线按 time 升序且 time 为带 +08:00 的 ISO 时间",
            len(tl_times) == len(items_tl)
            and all(tl_times[k] <= tl_times[k + 1] for k in range(len(tl_times) - 1)),
            f"times={[i.get('time') for i in items_tl]}",
        )
        rec.check(
            "⑥ 时间线 type 依次为 review/task/feedback/review，title 依次为 复核有效/生成处置任务/提交处置反馈/复查通过",
            [i.get("type") for i in items_tl] == ["review", "task", "feedback", "review"]
            and [i.get("title") for i in items_tl]
            == ["复核有效", "生成处置任务", "提交处置反馈", "复查通过"],
            f"types={[i.get('type') for i in items_tl]} titles={[i.get('title') for i in items_tl]}",
        )
        rec.check(
            "⑥ 首条 content=复核有效，系统按区域自动派发；末条 content=现场处置到位，同意归档",
            bool(items_tl)
            and items_tl[0].get("content") == "复核有效，系统按区域自动派发"
            and items_tl[-1].get("content") == "现场处置到位，同意归档",
            f"first_content={items_tl[0].get('content') if items_tl else None} "
            f"last_content={items_tl[-1].get('content') if items_tl else None}",
        )

        # ---- ⑦ 不存在事件 ----
        resp_nf, body_nf, data_nf = _get(client, "/events/999999", token)
        resp_nf_tl, body_nf_tl, data_nf_tl = _get(client, "/events/999999/timeline", token)
        rec.note(
            "⑦ 不存在事件响应",
            f"- `GET {BASE}/events/999999` → HTTP {resp_nf.status_code} `{json.dumps(body_nf, ensure_ascii=False)}`\n"
            f"- `GET {BASE}/events/999999/timeline` → HTTP {resp_nf_tl.status_code} `{json.dumps(body_nf_tl, ensure_ascii=False)}`",
        )
        rec.check(
            "⑦ GET /events/999999 返回 HTTP 404 / code == 40401 / message == '资源不存在' / data == null",
            resp_nf.status_code == 404
            and body_nf.get("code") == 40401
            and body_nf.get("message") == "资源不存在"
            and body_nf.get("data") is None,
            f"status={resp_nf.status_code} body={resp_nf.text[:400]}",
        )
        rec.check(
            "⑦ GET /events/999999/timeline 返回 HTTP 404 / code == 40401 / data == null",
            resp_nf_tl.status_code == 404
            and body_nf_tl.get("code") == 40401
            and body_nf_tl.get("data") is None,
            f"status={resp_nf_tl.status_code} body={resp_nf_tl.text[:400]}",
        )

        # ---- ⑧ 岗位账号跨区域 40301 ----
        resp_pa170, body_pa170, data_pa170 = _get(client, "/events/170", token_pa)
        resp_pa170_tl, body_pa170_tl, data_pa170_tl = _get(client, "/events/170/timeline", token_pa)
        resp_pa171, body_pa171, data_pa171 = _get(client, "/events/171", token_pa)
        rec.note(
            "⑧ 岗位账号跨区域与同区域详情响应",
            f"- post-lab `GET {BASE}/events/170` → HTTP {resp_pa170.status_code} `{json.dumps(body_pa170, ensure_ascii=False)}`\n"
            f"- post-lab `GET {BASE}/events/170/timeline` → HTTP {resp_pa170_tl.status_code} `{json.dumps(body_pa170_tl, ensure_ascii=False)}`\n"
            f"- post-lab `GET {BASE}/events/171` → HTTP {resp_pa171.status_code} code={body_pa171.get('code')} id={data_pa171.get('id')}",
        )
        rec.check(
            "⑧ post-lab（区域 2）访问区域 1 事件 170：HTTP 403 / code == 40301 / message == '无该操作权限' / data == null",
            resp_pa170.status_code == 403
            and body_pa170.get("code") == 40301
            and body_pa170.get("message") == "无该操作权限"
            and data_pa170 == {},
            f"status={resp_pa170.status_code} body={resp_pa170.text[:400]}",
        )
        rec.check(
            "⑧ post-lab 访问事件 170 时间线：HTTP 403 / code == 40301 / data == null",
            resp_pa170_tl.status_code == 403
            and body_pa170_tl.get("code") == 40301
            and data_pa170_tl == {},
            f"status={resp_pa170_tl.status_code} body={resp_pa170_tl.text[:400]}",
        )
        rec.check(
            "⑧ post-lab 访问本区域事件 171：HTTP 200 / code == 0 / data.id == 171",
            resp_pa171.status_code == 200
            and body_pa171.get("code") == 0
            and data_pa171.get("id") == 171,
            f"status={resp_pa171.status_code} body={resp_pa171.text[:300]}",
        )

        # ---- 只读确认：本次用例不应写入业务数据 ----
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS cnt FROM event WHERE id IN (170, 171, 181) AND status='pending'")
            pending_cnt = cur.fetchone()["cnt"]
            cur.execute("SELECT COALESCE(MAX(id),0) AS max_log FROM system_log")
            max_log_after = cur.fetchone()["max_log"]
        rec.check(
            "只读确认：事件 170/171 仍待复核、181 仍已归档，system_log 最大 id 未变",
            pending_cnt == 2 and max_log_after == max_log_before,
            f"pending_cnt={pending_cnt} max_log={max_log_before}->{max_log_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("用例执行未抛出异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"{rec.failed} 项断言失败，详见 {REPORT_PATH}"
