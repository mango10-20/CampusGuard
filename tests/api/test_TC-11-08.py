r"""TC-11-08 附件校验（API）：post-lab 对 processing 任务 68 上传空文件 / >5MB / 非 JPG/PNG/WebP
均 HTTP 400 / code=40001 且不落盘；合法 JPG/PNG/WebP 上传成功，落 static/feedback/ 并返回可访问链接；
上传不修改任务/事件状态、不写库不写日志；收尾删除本次文件恢复目录。

断言来源：openspec/specs/feedback-upload/spec.md「反馈附件上传端点」「附件文件类型与存储约束」、
docs/course/测试用例表.md TC-11-08、tests/CASES.md TC-11-08。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-11-08.py -q
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx
import pymysql

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://127.0.0.1:8000/api/v1"
ROOT_HTTP = "http://127.0.0.1:8000"
FEEDBACK_DIR = ROOT / "static" / "feedback"
REPORT_DIR = ROOT / "tests" / "reports"
RUN_TS = datetime.now().strftime("%Y%m%d_%H%M%S")
REPORT_PATH = REPORT_DIR / f"run_TC-11-08_{RUN_TS}.md"

EXPECTED_TASK_NO = "TK-20261216-9002"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 32
JPG = b"\xff\xd8\xff\xe0" + b"\x00\x10JFIF" + b"\x00" * 32
WEBP = b"RIFF" + (36).to_bytes(4, "little") + b"WEBP" + b"VP8 " + b"\x00" * 32
GIF = b"GIF89a" + b"\x00" * 32
TEXT = b"this is not an image"
TOO_BIG = b"\x89PNG\r\n\x1a\n" + b"\x00" * (5 * 1024 * 1024 + 1 - 8)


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
            f"# TC-11-08 执行报告（API） {RUN_TS}",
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


def _stats(cur):
    out = {}
    for t in ("disposal_feedback", "task_progress", "system_log", "event_review"):
        cur.execute(f"SELECT COUNT(*) AS c FROM {t}")
        c = cur.fetchone()["c"]
        cur.execute(f"SELECT COALESCE(MAX(id), 0) AS m FROM {t}")
        m = cur.fetchone()["m"]
        out[t] = (c, m)
    return out


def _dir_files():
    return sorted(p.name for p in FEEDBACK_DIR.iterdir()) if FEEDBACK_DIR.exists() else []


def test_TC_11_08_attachment_validation():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-11-08.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=30.0)
    root_client = httpx.Client(base_url=ROOT_HTTP, timeout=30.0)
    files_before = _dir_files()
    created_paths = []
    try:
        FEEDBACK_DIR.mkdir(parents=True, exist_ok=True)
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        # 动态选取 processing 任务：承接岗位账号与事件摄像头同区域、事件 processing。
        # 单独运行命中任务 68/事件 178/post-lab；run_all 顺序中 68 已被 TC-11-06 置为 pending_recheck，
        # 则命中前序遗留的 processing 任务。
        with conn.cursor() as cur:
            cur.execute(
                "SELECT t.id AS task_id, t.task_no, t.status, t.submitted_at, t.assignee_id, t.event_id, "
                "e.status AS event_status, e.camera_id, cam.area_id AS camera_area_id, u.username "
                "FROM disposal_task t JOIN event e ON e.id=t.event_id JOIN camera cam ON cam.id=e.camera_id "
                "JOIN user u ON u.id=t.assignee_id "
                "WHERE t.status='processing' AND e.status='processing' "
                "AND u.account_type='post' AND u.status=1 AND u.deleted_at IS NULL AND u.area_id=cam.area_id "
                "ORDER BY t.id LIMIT 1"
            )
            task_before = cur.fetchone()
            task_id = int(task_before["task_id"]) if task_before else 0
            event_id = int(task_before["event_id"]) if task_before else 0
            task_no = task_before["task_no"] if task_before else ""
            username = task_before["username"] if task_before else "post-lab"
            cur.execute("SELECT id, status FROM event WHERE id=%s", (event_id,))
            event_before = cur.fetchone()
            stats_before = _stats(cur)

        rec.note(
            "前置：动态选取 processing 任务",
            f"- 任务：`{json.dumps(task_before, ensure_ascii=False, default=str)}`\n"
            f"- 事件：`{json.dumps(event_before, ensure_ascii=False, default=str)}`\n"
            f"- static/feedback 文件：{files_before}\n"
            f"- 表计数/最大 id：{stats_before}",
        )
        login = client.post("/auth/login", json={"username": username, "password": "Post@123"})
        login_json = login.json() if login.content else {}
        token = (login_json.get("data") or {}).get("token") or ""
        headers = {"Authorization": f"Bearer {token}"}
        rec.note(
            f"前置：{username} 登录与基线",
            f"- 登录 HTTP {login.status_code} / code={login_json.get('code')} / token 非空={bool(token)}",
        )
        rec.check(
            f"前置：{username} 登录成功，任务 {task_id} processing、事件 {event_id} processing，static/feedback 为空",
            login.status_code == 200 and login_json.get("code") == 0 and bool(token)
            and task_before is not None
            and task_before["status"] == "processing" and task_before["submitted_at"] is None
            and event_before is not None and event_before["status"] == "processing"
            and files_before == [],
            f"login={login.status_code} task={task_before} event={event_before} files={files_before}",
        )

        # 非法上传：空文件、>5MB、伪装 jpg、GIF
        bad_cases = [
            ("①", "空文件", ("empty.png", b"", "image/png"), "附件文件不能为空"),
            ("②", ">5MB PNG", ("big.png", TOO_BIG, "image/png"), "附件大小不能超过 5MB"),
            ("③", "伪装 photo.jpg（纯文本）", ("photo.jpg", TEXT, "image/jpeg"), "仅支持 JPG/PNG/WebP 图片"),
            ("③", "GIF 魔数文件", ("anim.jpg", GIF, "image/jpeg"), "仅支持 JPG/PNG/WebP 图片"),
        ]
        bad_results = []
        for tag, label, file_tuple, expected_msg in bad_cases:
            r = client.post(f"/tasks/{task_id}/feedback/media", files={"file": file_tuple}, headers=headers)
            j = r.json() if r.content else {}
            bad_results.append((tag, label, expected_msg, r.status_code, j))
        rec.note(
            "非法附件上传",
            "\n".join(
                f"- {tag} {label}：HTTP {code} / code={j.get('code')} / message={j.get('message')} / data={j.get('data')}"
                for tag, label, _m, code, j in bad_results
            ),
        )
        for tag, label, expected_msg, code, j in bad_results:
            rec.check(
                f"{tag} {label}：HTTP 400 / code=40001 / message「{expected_msg}」/ data=null",
                code == 400 and j.get("code") == 40001 and j.get("message") == expected_msg and j.get("data") is None,
                f"status={code} body={str(j)[:300]}",
            )
        after_bad_files = _dir_files()
        rec.note("非法上传后目录", f"- static/feedback 文件：{after_bad_files}")
        rec.check(
            "非法上传后 static/feedback/ 不新增文件",
            after_bad_files == files_before,
            f"before={files_before} after={after_bad_files}",
        )

        # 合法上传：PNG / JPG / WebP
        good_cases = [
            ("④", "PNG", ("evidence.png", PNG, "image/png"), "png", "image/png"),
            ("⑤", "JPEG", ("evidence.jpg", JPG, "image/jpeg"), "jpg", "image/jpeg"),
            ("⑤", "WebP", ("evidence.webp", WEBP, "image/webp"), "webp", "image/webp"),
        ]
        good_results = []
        for tag, label, file_tuple, ext, mime in good_cases:
            r = client.post(f"/tasks/{task_id}/feedback/media", files={"file": file_tuple}, headers=headers)
            j = r.json() if r.content else {}
            d = j.get("data") or {}
            path_value = d.get("path") or ""
            if path_value:
                created_paths.append(path_value)
            static_resp = root_client.get(path_value) if path_value else None
            disk_path = ROOT / path_value.lstrip("/") if path_value else None
            disk_ok = bool(disk_path and disk_path.exists())
            disk_content_ok = bool(disk_path and disk_path.exists() and disk_path.read_bytes() == file_tuple[1])
            good_results.append(
                (
                    tag, label, ext, mime, file_tuple[1],
                    r.status_code, j,
                    static_resp.status_code if static_resp is not None else None,
                    len(static_resp.content) if static_resp is not None else None,
                    disk_ok, disk_content_ok,
                )
            )
        rec.note(
            "合法附件上传",
            "\n".join(
                f"- {tag} {label}：HTTP {code} / code={j.get('code')} / message={j.get('message')} / data={j.get('data')} / 静态 HTTP {static_code}（{static_len} 字节）/ 落盘={disk_ok} 内容一致={disk_content_ok}"
                for tag, label, _e, _m, _raw, code, j, static_code, static_len, disk_ok, disk_content_ok in good_results
            ),
        )
        for idx, (tag, label, ext, mime, raw, code, j, static_code, static_len, disk_ok, disk_content_ok) in enumerate(good_results):
            d = j.get("data") or {}
            path_value = d.get("path") or ""
            pattern = re.compile(rf"^/static/feedback/{re.escape(task_no)}-[0-9a-f]{{8}}\.{ext}$")
            rec.check(
                f"{tag} {label}：HTTP 200 / code=0 / path 匹配 {task_no}-[8位hex].{ext} / fileSize={len(raw)} / mimeType={mime}",
                code == 200
                and j.get("code") == 0
                and str(d.get("path", "")).endswith("." + ext)
                and bool(pattern.match(path_value))
                and d.get("fileSize") == len(raw)
                and d.get("mimeType") == mime,
                f"status={code} body={str(j)[:300]}",
            )
            rec.check(
                f"{tag} {label}：文件落 static/feedback/ 且内容与上传一致，GET {path_value} HTTP 200",
                disk_ok and disk_content_ok and static_code == 200 and static_len == len(raw),
                f"disk_ok={disk_ok} content_ok={disk_content_ok} static={static_code} len={static_len}",
            )

        # 数据库核对：三次合法与四次非法均不改任务/事件、不写反馈/进度/日志
        with conn.cursor() as cur:
            cur.execute("SELECT id, status, submitted_at FROM disposal_task WHERE id=%s", (task_id,))
            task_after = cur.fetchone()
            cur.execute("SELECT id, status FROM event WHERE id=%s", (event_id,))
            event_after = cur.fetchone()
            stats_after = _stats(cur)
        rec.note(
            "数据库：上传前后",
            f"- 任务 {task_id}：{task_after}；事件 {event_id}：{event_after}\n"
            f"- 表计数/最大 id：{stats_before} -> {stats_after}",
        )
        rec.check(
            f"DB：任务 {task_id} 仍 processing 且 submitted_at NULL，事件 {event_id} 仍 processing",
            task_after["status"] == "processing" and task_after["submitted_at"] is None and event_after["status"] == "processing",
            f"task={task_after} event={event_after}",
        )
        rec.check(
            "DB：disposal_feedback/task_progress/system_log/event_review 计数与最大 id 不变",
            stats_after == stats_before,
            f"before={stats_before} after={stats_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        for path_value in created_paths:
            try:
                target = ROOT / path_value.lstrip("/")
                if target.exists():
                    target.unlink()
            except Exception:
                pass
        files_after = _dir_files()
        if conn is not None:
            try:
                rec.check(
                    "收尾：删除本次落盘文件后 static/feedback/ 文件列表恢复执行前",
                    files_after == files_before,
                    f"before={files_before} after={files_after} created={created_paths}",
                )
            except Exception:
                pass
            conn.close()
        client.close()
        root_client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-11-08(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
