r"""TC-14-02 两套机制互斥（API）：规则新增/修改时 confirmFrames 与 stationaryThresholdPx 互斥校验。

校验 POST /rules（4 组非法组合）与 PUT /rules/1（静止阈值非 0）均 400 / 40001 / data=null，
文案分别为「火烟跌倒规则的静止阈值必须为 0」「火烟跌倒规则需设置连续确认帧数」
「跟踪类事件的连续确认帧数必须为 0」「违停/通道占用规则的静止阈值必须大于 0」；
detection_rule 总数与最大 id、规则 1/15 全字段、system_log 总数与最大 id、GET /rules 条数不变。

断言来源：openspec/specs/camera-config/spec.md「规则校验 / 两套机制互斥」、docs/04 §4、docs/05 §4、
tests/CASES.md TC-14-02。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-14-02.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-14-02_{RUN_TS}.md"

MSG_STATIONARY_ZERO = "参数校验失败：火烟跌倒规则的静止阈值必须为 0"
MSG_FRAMES_REQUIRED = "参数校验失败：火烟跌倒规则需设置连续确认帧数"
MSG_TRACK_FRAMES_ZERO = "参数校验失败：跟踪类事件的连续确认帧数必须为 0"
MSG_PARK_STATIONARY_POS = "参数校验失败：违停/通道占用规则的静止阈值必须大于 0"

RULE_FIELDS = (
    "id, camera_id, event_type, model_type, class_names, conf_threshold, confirm_frames, "
    "min_duration_sec, max_gap_frames, stationary_threshold_px, cooldown_sec, enabled"
)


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
            f"# TC-14-02 执行报告（API） {RUN_TS}",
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


def test_TC_14_02_rule_mechanism_exclusivity():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-14-02.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)

        # ---- 登录 admin ----
        resp_login = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        body_login = resp_login.json() if resp_login.content else {}
        token = _get(body_login, "data", "token")
        user_info = _get(body_login, "data", "user", default={}) or {}
        headers = {"Authorization": f"Bearer {token}"}
        rec.note(
            "登录 admin",
            f"- 响应：HTTP {resp_login.status_code} code={body_login.get('code')} user=`{json.dumps(user_info, ensure_ascii=False)}`",
        )
        if not rec.check(
            "admin 登录 HTTP 200 / code == 0 / token 非空 / accountType=personal / staffId=null / permissions 含 rule:manage",
            resp_login.status_code == 200
            and body_login.get("code") == 0
            and isinstance(token, str)
            and bool(token)
            and user_info.get("accountType") == "personal"
            and user_info.get("staffId") is None
            and "rule:manage" in (user_info.get("permissions") or []),
            f"status={resp_login.status_code} body={resp_login.text[:400]}",
        ):
            return

        # ---- 执行前基准 ----
        with conn.cursor() as cur:
            cur.execute("SELECT id, model_type, is_active, classes FROM model_version WHERE is_active=1 ORDER BY id")
            models = cur.fetchall()
            cur.execute(f"SELECT {RULE_FIELDS} FROM detection_rule WHERE id IN (1,15) ORDER BY id")
            rules_before = {int(r["id"]): r for r in cur.fetchall()}
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM detection_rule")
            r = cur.fetchone()
            rule_count_before, rule_max_before = int(r["c"]), int(r["m"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
            r = cur.fetchone()
            log_count_before, log_max_before = int(r["c"]), int(r["m"])
            cur.execute("SELECT COUNT(*) AS c FROM camera WHERE id IN (1,6) AND enabled=1")
            cameras_enabled = int(cur.fetchone()["c"])

        rules_resp_before = client.get("/rules", headers=headers)
        rules_json_before = rules_resp_before.json() if rules_resp_before.content else {}
        rules_list_before = rules_json_before.get("data") if isinstance(rules_json_before.get("data"), list) else []
        rec.note(
            "前置：模型、规则 1/15 与全局基准",
            f"- 启用模型：`{json.dumps(models, ensure_ascii=False, default=str)}`\n"
            f"- 规则 1：`{json.dumps(rules_before.get(1), ensure_ascii=False, default=str)}`\n"
            f"- 规则 15：`{json.dumps(rules_before.get(15), ensure_ascii=False, default=str)}`\n"
            f"- 全局：detection_rule={rule_count_before}/{rule_max_before} system_log={log_count_before}/{log_max_before}；"
            f"GET /rules 条数={len(rules_list_before)}",
        )
        model_types = {m["model_type"] for m in models}
        classes_by_type = {
            m["model_type"]: (json.loads(m["classes"]) if isinstance(m["classes"], str) else (m["classes"] or []))
            for m in models
        }
        rec.check(
            "前置：CAM-01（id=1）与 CAM-06（id=6）启用，存在启用 special（含 fire/flame）与 general（含 car）模型",
            cameras_enabled == 2
            and {"special", "general"} <= model_types
            and {"fire", "flame"} <= set(classes_by_type.get("special") or [])
            and "car" in (classes_by_type.get("general") or []),
            f"cameras_enabled={cameras_enabled} model_types={model_types} classes={classes_by_type}",
        )
        rule1 = rules_before.get(1) or {}
        rule15 = rules_before.get(15) or {}
        rec.check(
            "前置：规则 1（camera 1 / fire / class_names [\"fire\",\"flame\"] / confirm_frames=3 / stationary_threshold_px=0）；"
            "规则 15（camera 6 / illegal_park / class_names [\"car\",\"truck\",\"bus\"] / confirm_frames=0 / stationary_threshold_px=15）",
            rule1.get("camera_id") == 1
            and rule1.get("event_type") == "fire"
            and rule1.get("class_names") in ('["fire", "flame"]', '["fire","flame"]')
            and rule1.get("confirm_frames") == 3
            and rule1.get("stationary_threshold_px") == 0
            and rule15.get("camera_id") == 6
            and rule15.get("event_type") == "illegal_park"
            and rule15.get("class_names") in ('["car", "truck", "bus"]', '["car","truck","bus"]')
            and rule15.get("confirm_frames") == 0
            and rule15.get("stationary_threshold_px") == 15,
            f"rule1={rule1} rule15={rule15}",
        )
        if not rec.check(
            "前置：GET /rules HTTP 200 / code == 0 / 返回数组且条数 == detection_rule 总数",
            rules_resp_before.status_code == 200
            and rules_json_before.get("code") == 0
            and len(rules_list_before) == rule_count_before,
            f"status={rules_resp_before.status_code} len={len(rules_list_before)}",
        ):
            return

        # ---- 5 个非法请求 ----
        put_rule1 = {
            "cameraId": 1,
            "eventType": "fire",
            "modelType": "special",
            "classNames": ["fire", "flame"],
            "confThreshold": 0.35,
            "confirmFrames": 3,
            "minDurationSec": 2,
            "maxGapFrames": 3,
            "stationaryThresholdPx": 10,
            "cooldownSec": 60,
            "enabled": 1,
        }
        cases = [
            (
                "① POST /rules 火烟跌倒 confirmFrames=3 / stationaryThresholdPx=10",
                "post",
                "/rules",
                {
                    "cameraId": 1,
                    "eventType": "fire",
                    "modelType": "special",
                    "classNames": ["fire", "flame"],
                    "confThreshold": 0.35,
                    "confirmFrames": 3,
                    "stationaryThresholdPx": 10,
                    "cooldownSec": 60,
                    "enabled": 1,
                },
                MSG_STATIONARY_ZERO,
            ),
            (
                "② POST /rules 火烟跌倒 confirmFrames=0 / stationaryThresholdPx=0",
                "post",
                "/rules",
                {
                    "cameraId": 1,
                    "eventType": "fire",
                    "modelType": "special",
                    "classNames": ["fire", "flame"],
                    "confThreshold": 0.35,
                    "confirmFrames": 0,
                    "stationaryThresholdPx": 0,
                    "cooldownSec": 60,
                    "enabled": 1,
                },
                MSG_FRAMES_REQUIRED,
            ),
            (
                "③ POST /rules 违停 confirmFrames=3 / stationaryThresholdPx=15",
                "post",
                "/rules",
                {
                    "cameraId": 6,
                    "eventType": "illegal_park",
                    "modelType": "general",
                    "classNames": ["car"],
                    "confThreshold": 0.35,
                    "confirmFrames": 3,
                    "stationaryThresholdPx": 15,
                    "cooldownSec": 60,
                    "enabled": 1,
                },
                MSG_TRACK_FRAMES_ZERO,
            ),
            (
                "④ POST /rules 违停 confirmFrames=0 / stationaryThresholdPx=0",
                "post",
                "/rules",
                {
                    "cameraId": 6,
                    "eventType": "illegal_park",
                    "modelType": "general",
                    "classNames": ["car"],
                    "confThreshold": 0.35,
                    "confirmFrames": 0,
                    "stationaryThresholdPx": 0,
                    "cooldownSec": 60,
                    "enabled": 1,
                },
                MSG_PARK_STATIONARY_POS,
            ),
            (
                "⑤ PUT /rules/1 规则 1 合法全量字段仅 stationaryThresholdPx=10",
                "put",
                "/rules/1",
                put_rule1,
                MSG_STATIONARY_ZERO,
            ),
        ]
        logs = []
        results = []
        for label, method, url, body_req, expected_msg in cases:
            resp = client.request(method.upper(), url, json=body_req, headers=headers)
            body = resp.json() if resp.content else {}
            results.append((label, expected_msg, resp.status_code, body, resp.text[:400]))
            logs.append(
                f"- {label}：`{method.upper()} {BASE}{url}` body=`{json.dumps(body_req, ensure_ascii=False)}` "
                f"→ HTTP {resp.status_code} `{json.dumps(body, ensure_ascii=False)}`"
            )
        rec.note("5 个非法规则请求与响应", "\n".join(logs))
        for label, expected_msg, status_code, body, raw in results:
            rec.check(
                f"{label}：HTTP 400 / code == 40001 / message == {expected_msg} / data == null",
                status_code == 400
                and body.get("code") == 40001
                and body.get("message") == expected_msg
                and body.get("data") is None,
                f"status={status_code} body={raw}",
            )

        # ---- 数据库断言 ----
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM detection_rule")
            rule_after = cur.fetchone()
            cur.execute(f"SELECT {RULE_FIELDS} FROM detection_rule WHERE id IN (1,15) ORDER BY id")
            rules_after = {int(r["id"]): r for r in cur.fetchall()}
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
            log_after = cur.fetchone()
        rules_resp_after = client.get("/rules", headers=headers)
        rules_json_after = rules_resp_after.json() if rules_resp_after.content else {}
        rules_list_after = rules_json_after.get("data") if isinstance(rules_json_after.get("data"), list) else []
        rec.note(
            "5 个失败请求后的数据库与列表",
            f"- detection_rule：{rule_count_before}/{rule_max_before} → {rule_after}\n"
            f"- 规则 1：`{json.dumps(rules_after.get(1), ensure_ascii=False, default=str)}`\n"
            f"- 规则 15：`{json.dumps(rules_after.get(15), ensure_ascii=False, default=str)}`\n"
            f"- system_log：{log_count_before}/{log_max_before} → {log_after}\n"
            f"- GET /rules 条数：{len(rules_list_before)} → {len(rules_list_after)}",
        )
        rec.check(
            "库：detection_rule 总数与最大 id 不变",
            int(rule_after["c"]) == rule_count_before and int(rule_after["m"]) == rule_max_before,
            f"before={rule_count_before}/{rule_max_before} after={rule_after}",
        )
        rec.check(
            "库：规则 1 与规则 15 全字段不变（event_type/class_names/conf_threshold/confirm_frames/min_duration_sec/max_gap_frames/stationary_threshold_px/cooldown_sec/enabled）",
            rules_after.get(1) == rules_before.get(1) and rules_after.get(15) == rules_before.get(15),
            f"before={rules_before} after={rules_after}",
        )
        rec.check(
            "库：system_log 总数与最大 id 不变（无 rule.create/rule.update 日志）",
            int(log_after["c"]) == log_count_before and int(log_after["m"]) == log_max_before,
            f"before={log_count_before}/{log_max_before} after={log_after}",
        )
        rec.check(
            "GET /rules 条数不变",
            rules_resp_after.status_code == 200
            and rules_json_after.get("code") == 0
            and len(rules_list_after) == len(rules_list_before),
            f"status={rules_resp_after.status_code} before={len(rules_list_before)} after={len(rules_list_after)}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-14-02 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
