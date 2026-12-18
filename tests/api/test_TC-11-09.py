r"""TC-11-09 附件路径越界（API）：处置反馈提交 5 种非法 mediaPaths 均被拒绝。

动态选 processing 任务 T（优先 68），承接岗位账号 P 登录后依次提交 5 个非法附件路径：
(a) 其他任务真实存在的文件 (b) /static/feedback/../secret.jpg (c) 本任务编号但未上传文件
(d) 带查询串 (e) 含 .. 路径。每次均 400 / 40001「附件路径不合法或文件不存在，请重新上传」/ data=null；
每次失败后任务与事件保持 processing、进度与反馈数量不变、四表计数与最大 id 不变。
测试在 static/feedback/ 创建临时 PNG 文件（其他任务 task_no 前缀），收尾删除。

断言来源：openspec/specs/feedback-upload/spec.md「处置反馈附件引用校验 / 跨任务或不存在的附件路径被拒绝」、
docs/04 §6/§10、tests/CASES.md TC-11-09。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-11-09.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-11-09_{RUN_TS}.md"
MSG_BAD_MEDIA = "附件路径不合法或文件不存在，请重新上传"
CONTENT = "现场处置测试"
RESULT = "已处置"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 16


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
            f"# TC-11-09 执行报告（API） {RUN_TS}",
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


def test_TC_11_09_feedback_media_out_of_scope():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-11-09.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    temp_file = None
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)

        # ---- 登录 admin ----
        resp_ad = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        body_ad = resp_ad.json() if resp_ad.content else {}
        token_ad = _get(body_ad, "data", "token")
        user_ad = _get(body_ad, "data", "user", default={}) or {}
        headers_ad = {"Authorization": f"Bearer {token_ad}"}
        if not rec.check(
            "admin 登录 HTTP 200 / code == 0 / token 非空 / accountType=personal / staffId=null / permissions 含 task:view",
            resp_ad.status_code == 200
            and body_ad.get("code") == 0
            and isinstance(token_ad, str)
            and bool(token_ad)
            and user_ad.get("accountType") == "personal"
            and user_ad.get("staffId") is None
            and "task:view" in (user_ad.get("permissions") or []),
            f"status={resp_ad.status_code} user={user_ad}",
        ):
            return

        # ---- 动态选取 processing 任务/事件/岗位账号 P/值守人 S ----
        with conn.cursor() as cur:
            cur.execute(
                "SELECT t.id AS task_id, t.task_no, t.status, t.submitted_at, t.finished_at, t.handler_staff_id, "
                "t.event_id, e.event_no, e.status AS event_status, e.camera_id, cam.area_id AS camera_area_id, "
                "u.id AS user_id, u.username, u.real_name, u.area_id AS user_area_id, "
                "st.name AS staff_name, st.area_id AS staff_area_id, st.enabled AS staff_enabled "
                "FROM disposal_task t JOIN event e ON e.id=t.event_id JOIN camera cam ON cam.id=e.camera_id "
                "JOIN user u ON u.id=t.assignee_id LEFT JOIN staff st ON st.id=t.handler_staff_id "
                "WHERE t.status='processing' AND e.status='processing' "
                "AND u.account_type='post' AND u.status=1 AND u.deleted_at IS NULL AND u.area_id=cam.area_id "
                "ORDER BY t.id LIMIT 1"
            )
            target = cur.fetchone()
            if target is None:
                rec.check("前置：存在 processing 任务且承接岗位账号与事件摄像头同区域", False, "无候选任务")
                return
            task_id = int(target["task_id"])
            event_id = int(target["event_id"])
            task_no = target["task_no"]
            username = target["username"]
            camera_area_id = int(target["camera_area_id"])
            # 值守人 S：取任务 handler_staff_id；停用或缺失则取该区域首个启用人员
            cur.execute("SELECT id, name, area_id, enabled FROM staff WHERE id=%s", (target["handler_staff_id"],))
            staff_row = cur.fetchone()
            if staff_row is None or int(staff_row["enabled"]) != 1 or int(staff_row["area_id"]) != camera_area_id:
                cur.execute(
                    "SELECT id, name, area_id, enabled FROM staff WHERE area_id=%s AND enabled=1 ORDER BY id LIMIT 1",
                    (camera_area_id,),
                )
                staff_row = cur.fetchone()
            if staff_row is None:
                rec.check("前置：存在启用值守人 S", False, "无启用人员")
                return
            staff_id = int(staff_row["id"])
            staff_name = staff_row["name"]
            # 其他任务的 task_no
            cur.execute(
                "SELECT task_no FROM disposal_task WHERE id != %s AND task_no != %s ORDER BY id LIMIT 1",
                (task_id, task_no),
            )
            other_row = cur.fetchone()
            if other_row is None:
                rec.check("前置：存在其他任务的 task_no", False, "无其他任务")
                return
            other_task_no = other_row["task_no"]

            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM disposal_feedback")
            r = cur.fetchone()
            fb_count_before, fb_max_before = int(r["c"]), int(r["m"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM task_progress")
            r = cur.fetchone()
            tp_count_before, tp_max_before = int(r["c"]), int(r["m"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
            r = cur.fetchone()
            log_count_before, log_max_before = int(r["c"]), int(r["m"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM event_review")
            r = cur.fetchone()
            rv_count_before, rv_max_before = int(r["c"]), int(r["m"])

        # 登录岗位账号 P
        resp_p = client.post("/auth/login", json={"username": username, "password": "Post@123"})
        body_p = resp_p.json() if resp_p.content else {}
        token_p = _get(body_p, "data", "token")
        user_p = _get(body_p, "data", "user", default={}) or {}
        headers_p = {"Authorization": f"Bearer {token_p}"}
        rec.note(
            "前置：动态选定的任务 T / 岗位账号 P / 值守人 S / 其他任务",
            f"- 任务 T：id={task_id} task_no={task_no} status={target['status']} submitted_at={target['submitted_at']} "
            f"finished_at={target['finished_at']} handler_staff_id={target['handler_staff_id']}\n"
            f"- 事件：id={event_id} event_no={target['event_no']} status={target['event_status']}\n"
            f"- 岗位账号 P：{username}（id={target['user_id']}，area={target['user_area_id']}，摄像头 area={camera_area_id}）；"
            f"登录响应 HTTP {resp_p.status_code} user=`{json.dumps(user_p, ensure_ascii=False)}`\n"
            f"- 值守人 S：id={staff_id} name={staff_name} area={staff_row['area_id']} enabled={staff_row['enabled']}\n"
            f"- 其他任务 task_no：{other_task_no}\n"
            f"- 全局基准：disposal_feedback={fb_count_before}/{fb_max_before} task_progress={tp_count_before}/{tp_max_before} "
            f"system_log={log_count_before}/{log_max_before} event_review={rv_count_before}/{rv_max_before}",
        )
        if not rec.check(
            f"{username} 登录 HTTP 200 / code == 0 / token 非空 / accountType=post / areaId={camera_area_id} / permissions 含 task:handle",
            resp_p.status_code == 200
            and body_p.get("code") == 0
            and isinstance(token_p, str)
            and bool(token_p)
            and user_p.get("accountType") == "post"
            and user_p.get("areaId") == camera_area_id
            and "task:handle" in (user_p.get("permissions") or []),
            f"status={resp_p.status_code} user={user_p}",
        ):
            return
        rec.check(
            f"前置：任务 {task_id}（{task_no}）与事件 {event_id} 均为 processing、值守人 S={staff_id}（{staff_name}）启用且同区域、other_task_no != T.task_no",
            target["status"] == "processing"
            and target["event_status"] == "processing"
            and staff_row["enabled"] == 1
            and int(staff_row["area_id"]) == camera_area_id
            and other_task_no != task_no,
            f"target={target} staff={staff_row}",
        )

        # 执行前详情基线
        detail_before_resp = client.get(f"/tasks/{task_id}", headers=headers_ad)
        detail_before_json = detail_before_resp.json() if detail_before_resp.content else {}
        detail_before = detail_before_json.get("data") or {}
        progress_len_before = len(detail_before.get("progress") or [])
        feedbacks_len_before = len(detail_before.get("feedbacks") or [])
        rec.check(
            f"前置：GET /tasks/{task_id}（admin）HTTP 200 / progress 数量 {progress_len_before} / feedbacks 数量 {feedbacks_len_before}",
            detail_before_resp.status_code == 200
            and detail_before_json.get("code") == 0
            and detail_before.get("status") == "processing"
            and _get(detail_before, "event", "eventStatus") == "processing",
            f"status={detail_before_resp.status_code} detail={ {k: detail_before.get(k) for k in ('status', 'event')} }",
        )

        # ---- 创建临时文件（其他任务真实存在的文件） ----
        feedback_dir = ROOT / "static" / "feedback"
        feedback_dir.mkdir(parents=True, exist_ok=True)
        temp_file = feedback_dir / f"{other_task_no}-tc1109test.png"
        temp_file.write_bytes(PNG_BYTES)
        path_a = f"/static/feedback/{other_task_no}-tc1109test.png"
        rec.check(
            f"前置：临时文件已创建且存在（{temp_file.name}）",
            temp_file.is_file() and temp_file.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n",
            f"file={temp_file} exists={temp_file.is_file()}",
        )

        paths = [
            ("(a) 其他任务真实存在的文件", path_a),
            ("(b) /static/feedback/../secret.jpg", "/static/feedback/../secret.jpg"),
            ("(c) 本任务编号未上传文件", f"/static/feedback/{task_no}-deadbeef.jpg"),
            ("(d) 带查询串", f"/static/feedback/{task_no}-deadbeef.jpg?x=1"),
            ("(e) 含 .. 路径", f"/static/feedback/{task_no}-../x.jpg"),
        ]
        req_logs = []
        detail_logs = []
        db_logs = []
        for idx, (label, path) in enumerate(paths, 1):
            body_req = {"staffId": staff_id, "content": CONTENT, "result": RESULT, "mediaPaths": [path]}
            resp = client.post(f"/tasks/{task_id}/feedback", json=body_req, headers=headers_p)
            body = resp.json() if resp.content else {}
            req_logs.append(
                f"- {label}：`POST {BASE}/tasks/{task_id}/feedback` body=`{json.dumps(body_req, ensure_ascii=False)}` "
                f"→ HTTP {resp.status_code} `{json.dumps(body, ensure_ascii=False)}`"
            )
            rec.check(
                f"{label}：HTTP 400 / code == 40001 / message == {MSG_BAD_MEDIA} / data == null",
                resp.status_code == 400
                and body.get("code") == 40001
                and body.get("message") == MSG_BAD_MEDIA
                and body.get("data") is None,
                f"status={resp.status_code} body={resp.text[:400]}",
            )

            # 每次失败后：数据库状态、计数与详情
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, status, submitted_at, finished_at FROM disposal_task WHERE id=%s", (task_id,)
                )
                t_after = cur.fetchone()
                cur.execute("SELECT id, status FROM event WHERE id=%s", (event_id,))
                e_after = cur.fetchone()
                cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM disposal_feedback")
                fb_now = cur.fetchone()
                cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM task_progress")
                tp_now = cur.fetchone()
                cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
                log_now = cur.fetchone()
                cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM event_review")
                rv_now = cur.fetchone()

            d_resp = client.get(f"/tasks/{task_id}", headers=headers_ad)
            d_json = d_resp.json() if d_resp.content else {}
            d = d_json.get("data") or {}
            ev_resp = client.get(f"/events/{event_id}", headers=headers_ad)
            ev_json = ev_resp.json() if ev_resp.content else {}
            ev_data = ev_json.get("data") or {}
            db_logs.append(
                f"- 第 {idx} 次失败后：task={ {k: t_after.get(k) for k in ('status', 'submitted_at', 'finished_at')} } "
                f"event_status={e_after.get('status')} fb={fb_now} tp={tp_now} log={log_now} rv={rv_now} "
                f"detail: status={d.get('status')} eventStatus={_get(d, 'event', 'eventStatus')} "
                f"progress={len(d.get('progress') or [])} feedbacks={len(d.get('feedbacks') or [])} eventDetail={ev_data.get('status')}"
            )
            detail_logs.append(
                f"- 第 {idx} 次失败后 GET /tasks/{task_id} HTTP {d_resp.status_code}，GET /events/{event_id} HTTP {ev_resp.status_code}"
            )
            rec.check(
                f"第 {idx} 次失败后：任务与事件保持 processing、submitted_at/finished_at 不变、四表总数与最大 id 不变、"
                f"详情 progress/feedbacks 数量不变（{progress_len_before}/{feedbacks_len_before}）、事件详情 processing",
                t_after is not None
                and t_after["status"] == "processing"
                and t_after["submitted_at"] == target["submitted_at"]
                and t_after["finished_at"] == target["finished_at"]
                and e_after is not None
                and e_after["status"] == "processing"
                and int(fb_now["c"]) == fb_count_before
                and int(fb_now["m"]) == fb_max_before
                and int(tp_now["c"]) == tp_count_before
                and int(tp_now["m"]) == tp_max_before
                and int(log_now["c"]) == log_count_before
                and int(log_now["m"]) == log_max_before
                and int(rv_now["c"]) == rv_count_before
                and int(rv_now["m"]) == rv_max_before
                and d_resp.status_code == 200
                and d_json.get("code") == 0
                and d.get("status") == "processing"
                and _get(d, "event", "eventStatus") == "processing"
                and len(d.get("progress") or []) == progress_len_before
                and len(d.get("feedbacks") or []) == feedbacks_len_before
                and ev_resp.status_code == 200
                and ev_json.get("code") == 0
                and ev_data.get("status") == "processing",
                f"task={t_after} event={e_after} fb={fb_now} tp={tp_now} log={log_now} rv={rv_now} "
                f"detail_status={d.get('status')} ev={ev_data.get('status')}",
            )
        rec.note("5 个非法附件路径请求与响应", "\n".join(req_logs))
        rec.note("每次失败后的详情查询", "\n".join(detail_logs))
        rec.note("每次失败后的数据库状态", "\n".join(db_logs))

        # ---- 最终汇总断言 ----
        with conn.cursor() as cur:
            cur.execute("SELECT id, status, submitted_at, finished_at FROM disposal_task WHERE id=%s", (task_id,))
            task_final = cur.fetchone()
            cur.execute("SELECT id, status FROM event WHERE id=%s", (event_id,))
            event_final = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM disposal_feedback")
            fb_final = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM task_progress")
            tp_final = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
            log_final = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM event_review")
            rv_final = cur.fetchone()
        d_final_resp = client.get(f"/tasks/{task_id}", headers=headers_ad)
        d_final_json = d_final_resp.json() if d_final_resp.content else {}
        d_final = d_final_json.get("data") or {}
        rec.note(
            "最终汇总",
            f"- 任务 {task_id}：`{json.dumps(task_final, ensure_ascii=False, default=str)}`\n"
            f"- 事件 {event_id}：`{json.dumps(event_final, ensure_ascii=False, default=str)}`\n"
            f"- 四表：disposal_feedback {fb_count_before}/{fb_max_before} → {fb_final}；"
            f"task_progress {tp_count_before}/{tp_max_before} → {tp_final}；"
            f"system_log {log_count_before}/{log_max_before} → {log_final}；"
            f"event_review {rv_count_before}/{rv_max_before} → {rv_final}\n"
            f"- 最终详情：status={d_final.get('status')} progress={len(d_final.get('progress') or [])} feedbacks={len(d_final.get('feedbacks') or [])}",
        )
        rec.check(
            "汇总：任务 T 保持 processing、submitted_at/finished_at 不变；事件保持 processing",
            task_final is not None
            and task_final["status"] == "processing"
            and task_final["submitted_at"] == target["submitted_at"]
            and task_final["finished_at"] == target["finished_at"]
            and event_final is not None
            and event_final["status"] == "processing",
            f"task_final={task_final} event_final={event_final}",
        )
        rec.check(
            "汇总：disposal_feedback / task_progress / system_log / event_review 总数与最大 id 均不变",
            int(fb_final["c"]) == fb_count_before
            and int(fb_final["m"]) == fb_max_before
            and int(tp_final["c"]) == tp_count_before
            and int(tp_final["m"]) == tp_max_before
            and int(log_final["c"]) == log_count_before
            and int(log_final["m"]) == log_max_before
            and int(rv_final["c"]) == rv_count_before
            and int(rv_final["m"]) == rv_max_before,
            f"fb={fb_final} tp={tp_final} log={log_final} rv={rv_final}",
        )
        rec.check(
            f"汇总：详情 progress/feedbacks 数量仍为 {progress_len_before}/{feedbacks_len_before}",
            d_final_resp.status_code == 200
            and d_final_json.get("code") == 0
            and len(d_final.get("progress") or []) == progress_len_before
            and len(d_final.get("feedbacks") or []) == feedbacks_len_before,
            f"progress={len(d_final.get('progress') or [])} feedbacks={len(d_final.get('feedbacks') or [])}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if temp_file is not None:
            try:
                if temp_file.exists():
                    temp_file.unlink()
            except Exception:
                pass
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-11-09 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
