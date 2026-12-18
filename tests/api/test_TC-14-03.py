r"""TC-14-03 命中类别含 cloud（API）：规则命中类别排除模型字典中的历史类 cloud。

校验 POST /rules（classNames 为 ["cloud"] / ["smoke","cloud"] / ["cloud","cloud"]）与
PUT /rules/4（classNames 改为 ["cloud"]）均 400 / 40001「参数校验失败：命中类别不能包含 cloud」/ data=null；
detection_rule 总数与最大 id、规则 4 全字段、system_log 总数与最大 id、GET /rules?cameraId=1 条数不变；
GET /models/active 的 special.classes 仍含 cloud。

断言来源：openspec/specs/camera-config/spec.md「规则校验 / 命中类别必须属于模型且排除 cloud」、
docs/04 §4、docs/05 §4、tests/CASES.md TC-14-03。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-14-03.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-14-03_{RUN_TS}.md"

MSG_CLOUD = "参数校验失败：命中类别不能包含 cloud"
RULE_FIELDS = (
    "id, camera_id, event_type, model_type, class_names, conf_threshold, confirm_frames, "
    "min_duration_sec, max_gap_frames, stationary_threshold_px, cooldown_sec, enabled"
)
SPECIAL_CLASSES = {"cloud", "fall", "fire", "flame", "smoke"}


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
            f"# TC-14-03 执行报告（API） {RUN_TS}",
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


def _as_classes(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except Exception:
            return []
    return value if isinstance(value, list) else []


def test_TC_14_03_class_cloud_rejected():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-14-03.py -q"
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

        # ---- 前置：模型 special.classes 与规则 4 ----
        models_before_resp = client.get("/models/active", headers=headers)
        models_before_json = models_before_resp.json() if models_before_resp.content else {}
        special_before = _get(models_before_json, "data", "special", default={}) or {}
        special_classes_before = _as_classes(special_before.get("classes"))

        rules_resp_before = client.get("/rules", params={"cameraId": 1}, headers=headers)
        rules_json_before = rules_resp_before.json() if rules_resp_before.content else {}
        rules_list_before = rules_json_before.get("data") if isinstance(rules_json_before.get("data"), list) else []
        with conn.cursor() as cur:
            cur.execute(f"SELECT {RULE_FIELDS} FROM detection_rule WHERE id=4")
            rule4_before = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM detection_rule")
            r = cur.fetchone()
            rule_count_before, rule_max_before = int(r["c"]), int(r["m"])
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
            r = cur.fetchone()
            log_count_before, log_max_before = int(r["c"]), int(r["m"])
        rec.note(
            "前置：模型 special、规则 4 与全局基准",
            f"- GET /models/active special：`{json.dumps(special_before, ensure_ascii=False, default=str)}`\n"
            f"- 规则 4：`{json.dumps(rule4_before, ensure_ascii=False, default=str)}`\n"
            f"- GET /rules?cameraId=1 条数={len(rules_list_before)}；detection_rule={rule_count_before}/{rule_max_before} "
            f"system_log={log_count_before}/{log_max_before}",
        )
        rec.check(
            "前置：启用模型 special.classes 为 [\"cloud\",\"fall\",\"fire\",\"flame\",\"smoke\"]（含 cloud）",
            models_before_resp.status_code == 200
            and models_before_json.get("code") == 0
            and set(special_classes_before) == SPECIAL_CLASSES,
            f"status={models_before_resp.status_code} special={special_before}",
        )
        rec.check(
            "前置：规则 4（camera 1 / smoke / class_names [\"smoke\"]）存在，GET /rules?cameraId=1 正常",
            rule4_before is not None
            and rule4_before.get("camera_id") == 1
            and rule4_before.get("event_type") == "smoke"
            and _as_classes(rule4_before.get("class_names")) == ["smoke"]
            and rules_resp_before.status_code == 200
            and rules_json_before.get("code") == 0,
            f"rule4={rule4_before} rules_status={rules_resp_before.status_code}",
        )

        # ---- 4 个非法请求 ----
        base_post = {
            "cameraId": 1,
            "eventType": "smoke",
            "modelType": "special",
            "confThreshold": 0.35,
            "confirmFrames": 5,
            "minDurationSec": 0,
            "maxGapFrames": 0,
            "stationaryThresholdPx": 0,
            "cooldownSec": 60,
            "enabled": 1,
        }
        put_rule4 = {
            "cameraId": 1,
            "eventType": "smoke",
            "modelType": "special",
            "classNames": ["cloud"],
            "confThreshold": 0.4,
            "confirmFrames": 5,
            "minDurationSec": 3,
            "maxGapFrames": 4,
            "stationaryThresholdPx": 0,
            "cooldownSec": 90,
            "enabled": 1,
        }
        cases = [
            ("① POST /rules classNames=[\"cloud\"]", "post", "/rules", {**base_post, "classNames": ["cloud"]}),
            ("② POST /rules classNames=[\"smoke\",\"cloud\"]", "post", "/rules", {**base_post, "classNames": ["smoke", "cloud"]}),
            ("③ POST /rules classNames=[\"cloud\",\"cloud\"]", "post", "/rules", {**base_post, "classNames": ["cloud", "cloud"]}),
            ("④ PUT /rules/4 合法全量字段仅 classNames=[\"cloud\"]", "put", "/rules/4", put_rule4),
        ]
        logs = []
        results = []
        for label, method, url, body_req in cases:
            resp = client.request(method.upper(), url, json=body_req, headers=headers)
            body = resp.json() if resp.content else {}
            results.append((label, resp.status_code, body, resp.text[:400]))
            logs.append(
                f"- {label}：`{method.upper()} {BASE}{url}` body=`{json.dumps(body_req, ensure_ascii=False)}` "
                f"→ HTTP {resp.status_code} `{json.dumps(body, ensure_ascii=False)}`"
            )
        rec.note("4 个 classNames 含 cloud 的请求与响应", "\n".join(logs))
        for label, status_code, body, raw in results:
            rec.check(
                f"{label}：HTTP 400 / code == 40001 / message == {MSG_CLOUD} / data == null",
                status_code == 400
                and body.get("code") == 40001
                and body.get("message") == MSG_CLOUD
                and body.get("data") is None,
                f"status={status_code} body={raw}",
            )

        # ---- 数据库与查询断言 ----
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM detection_rule")
            rule_after = cur.fetchone()
            cur.execute(f"SELECT {RULE_FIELDS} FROM detection_rule WHERE id=4")
            rule4_after = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id),0) AS m FROM system_log")
            log_after = cur.fetchone()
        rules_resp_after = client.get("/rules", params={"cameraId": 1}, headers=headers)
        rules_json_after = rules_resp_after.json() if rules_resp_after.content else {}
        rules_list_after = rules_json_after.get("data") if isinstance(rules_json_after.get("data"), list) else []
        models_after_resp = client.get("/models/active", headers=headers)
        models_after_json = models_after_resp.json() if models_after_resp.content else {}
        special_after = _get(models_after_json, "data", "special", default={}) or {}
        special_classes_after = _as_classes(special_after.get("classes"))
        rec.note(
            "4 个失败请求后的数据库、规则列表与模型字典",
            f"- detection_rule：{rule_count_before}/{rule_max_before} → {rule_after}\n"
            f"- 规则 4：`{json.dumps(rule4_after, ensure_ascii=False, default=str)}`\n"
            f"- system_log：{log_count_before}/{log_max_before} → {log_after}\n"
            f"- GET /rules?cameraId=1 条数：{len(rules_list_before)} → {len(rules_list_after)}\n"
            f"- GET /models/active special.classes：`{json.dumps(special_classes_after, ensure_ascii=False)}`",
        )
        rec.check(
            "库：detection_rule 总数与最大 id 不变",
            int(rule_after["c"]) == rule_count_before and int(rule_after["m"]) == rule_max_before,
            f"before={rule_count_before}/{rule_max_before} after={rule_after}",
        )
        rec.check(
            "库：规则 4 的 class_names == [\"smoke\"] 且全字段不变",
            rule4_after == rule4_before and _as_classes(rule4_after.get("class_names")) == ["smoke"],
            f"before={rule4_before} after={rule4_after}",
        )
        rec.check(
            "库：system_log 总数与最大 id 不变（无 rule.create/rule.update 日志）",
            int(log_after["c"]) == log_count_before and int(log_after["m"]) == log_max_before,
            f"before={log_count_before}/{log_max_before} after={log_after}",
        )
        rec.check(
            "GET /rules?cameraId=1 返回条数不变",
            rules_resp_after.status_code == 200
            and rules_json_after.get("code") == 0
            and len(rules_list_after) == len(rules_list_before),
            f"status={rules_resp_after.status_code} before={len(rules_list_before)} after={len(rules_list_after)}",
        )
        rec.check(
            "GET /models/active 的 special.classes 仍含 cloud（字典保留历史类，规则校验拒绝）",
            models_after_resp.status_code == 200
            and models_after_json.get("code") == 0
            and "cloud" in special_classes_after
            and set(special_classes_after) == SPECIAL_CLASSES,
            f"status={models_after_resp.status_code} classes={special_classes_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-14-03 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
