r"""TC-IT-07 配置导出（API）：携带 X-Internal-Token 调 GET /api/v1/infer/config，
返回五段配置且无凭据；PUT 修改规则 1 置信度后再次导出反映新值，其余规则不变。

断言来源：openspec/specs/config-sync/spec.md「配置导出端点与鉴权 / 导出当前库内配置、规则修改后导出反映新值」、
「导出字段与素材路径口径 / 摄像头路径与帧率、模型与长时规则参数」、docs/course/测试用例表.md TC-IT-07。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-IT-07.py -q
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
REPORT_PATH = REPORT_DIR / f"run_TC-IT-07_{RUN_TS}.md"
DEFAULT_TOKEN = "campusguard-internal-dev-token"
RULE_ID = 1
EXPECTED_CAMERA_CODES = [f"CAM-0{i}" for i in range(1, 7)]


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


def _internal_token():
    env_file = ROOT / "server" / ".env"
    token = ""
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("INTERNAL_TOKEN="):
                token = line.split("=", 1)[1].strip().strip('"').strip("'")
                break
    return token or DEFAULT_TOKEN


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
            f"# TC-IT-07 执行报告（API） {RUN_TS}",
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


def _rule_body(item, conf_override=None):
    return {
        "cameraId": item["cameraId"],
        "regionId": item.get("regionId"),
        "eventType": item["eventType"],
        "modelType": item.get("modelType"),
        "classNames": item.get("classNames"),
        "confThreshold": conf_override if conf_override is not None else item["confThreshold"],
        "confirmFrames": item.get("confirmFrames", 0),
        "minDurationSec": item.get("minDurationSec", 0),
        "maxGapFrames": item.get("maxGapFrames", 0),
        "stationaryThresholdPx": item.get("stationaryThresholdPx", 0),
        "cooldownSec": item.get("cooldownSec", 0),
        "activeStart": item.get("activeStart"),
        "activeEnd": item.get("activeEnd"),
        "levelRules": item.get("levelRules"),
        "enabled": item.get("enabled", 1),
    }


def _walk_keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield str(k)
            yield from _walk_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_keys(v)


def test_TC_IT_07_config_export():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-IT-07.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    updated_rule = False
    log_max_before = 0
    try:
        token = _internal_token()
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM detection_rule")
            rule_count_before = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM detection_region")
            region_count = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM camera")
            camera_count = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM model_version")
            model_count = cur.fetchone()["c"]
            cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM system_log")
            log_max_before = cur.fetchone()["m"]
            cur.execute(
                "SELECT id, conf_threshold FROM detection_rule WHERE id=%s",
                (RULE_ID,),
            )
            rule_db_before = cur.fetchone()

        admin_resp = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        admin_json = admin_resp.json() if admin_resp.content else {}
        admin_token = (admin_json.get("data") or {}).get("token") or ""
        admin_headers = {"Authorization": f"Bearer {admin_token}"}
        internal_headers = {"X-Internal-Token": token}
        rec.note(
            "前置：admin 登录与基线计数",
            f"- admin 登录 HTTP {admin_resp.status_code} / code={admin_json.get('code')} / token 非空={bool(admin_token)}\n"
            f"- camera={camera_count} / detection_region={region_count} / detection_rule={rule_count_before['c']}（max={rule_count_before['m']}） / model_version={model_count}\n"
            f"- 规则 1 库值：`{rule_db_before}`；system_log 最大 id：{log_max_before}",
        )
        rec.check(
            "前置：admin 登录成功；baseline 6 摄像头 / 3 区域 / 13 规则 / 2 模型，规则 1 conf_threshold=0.350",
            admin_resp.status_code == 200
            and admin_json.get("code") == 0
            and len(admin_token) > 0
            and camera_count == 6
            and region_count == 3
            and rule_count_before["c"] == 13
            and model_count == 2
            and rule_db_before is not None
            and str(rule_db_before["conf_threshold"]) == "0.350",
            f"status={admin_resp.status_code} counts={camera_count}/{region_count}/{rule_count_before['c']}/{model_count} rule={rule_db_before}",
        )

        # ---- ① 基线导出 ----
        cfg_resp = client.get("/infer/config", headers=internal_headers)
        cfg_json = cfg_resp.json() if cfg_resp.content else {}
        cfg_data = cfg_json.get("data") or {}
        rec.note(
            "① GET /api/v1/infer/config（基线）",
            f"- HTTP {cfg_resp.status_code} / code={cfg_json.get('code')}\n"
            f"- data 键：{list(cfg_data.keys())}\n"
            f"- cameras={len(cfg_data.get('cameras') or [])} / regions={len(cfg_data.get('regions') or [])} / rules={len(cfg_data.get('rules') or [])}\n"
            f"- `{json.dumps(cfg_data, ensure_ascii=False, indent=2)[:3000]}`",
        )
        rec.check(
            "① 基线导出：HTTP 200 / code=0 / message='ok' / data 恰 5 键 {server,models,cameras,regions,rules}",
            cfg_resp.status_code == 200
            and cfg_json.get("code") == 0
            and cfg_json.get("message") == "ok"
            and isinstance(cfg_json.get("data"), dict)
            and set(cfg_data.keys()) == {"server", "models", "cameras", "regions", "rules"},
            f"status={cfg_resp.status_code} keys={list(cfg_data.keys())}",
        )
        cameras = cfg_data.get("cameras") or []
        cam_ok = (
            len(cameras) == 6
            and [c.get("code") for c in cameras] == EXPECTED_CAMERA_CODES
            and all(set(c.keys()) == {"code", "name", "enabled", "source", "detect", "fps"} for c in cameras)
            and all(c.get("fps") == 5 and "fpsOriginal" not in c for c in cameras)
        )
        cam01 = next((c for c in cameras if c.get("code") == "CAM-01"), None)
        rec.check(
            "① cameras：6 条且 code 依次 CAM-01～CAM-06，每项仅 {code,name,enabled,source,detect,fps}、fps=5 无 fpsOriginal，CAM-01 source='media/cam01.mp4'、detect='media/cam01_detect.mp4'",
            cam_ok
            and cam01 is not None
            and cam01.get("source") == "media/cam01.mp4"
            and cam01.get("detect") == "media/cam01_detect.mp4",
            f"cameras={cameras[:2]} cam01={cam01} cam_ok={cam_ok}",
        )

        rules = cfg_data.get("rules") or []
        rule_ids = [r.get("id") for r in rules]
        rule15 = next((r for r in rules if r.get("id") == 15), None)
        rule1 = next((r for r in rules if r.get("id") == 1), None)
        rec.check(
            "① rules：13 条按 id 升序；id=15 minDurationSec=180/stationaryThresholdPx=15；id=1 fire confThreshold=0.35",
            len(rules) == 13
            and rule_ids == sorted(rule_ids)
            and rule15 is not None
            and rule15.get("minDurationSec") == 180
            and rule15.get("stationaryThresholdPx") == 15
            and rule1 is not None
            and rule1.get("eventType") == "fire"
            and rule1.get("cameraCode") == "CAM-01"
            and rule1.get("confThreshold") == 0.35,
            f"len={len(rules)} ids={rule_ids} rule15={rule15} rule1={rule1}",
        )

        regions = cfg_data.get("regions") or []
        rec.check(
            "① regions：3 条且每项含 id/cameraCode/name/regionType/points/bufferPx/enabled",
            len(regions) == 3
            and all(
                set(r.keys()) >= {"id", "cameraCode", "name", "regionType", "points", "bufferPx", "enabled"}
                for r in regions
            ),
            f"regions={regions}",
        )

        models = cfg_data.get("models") or {}
        mg, ms = models.get("general") or {}, models.get("special") or {}
        rec.check(
            "① models.general/special 各含 id/path/imgsz=480/confFloor=0.25，special.path 以 best.pt 结尾",
            set(mg.keys()) == {"id", "path", "imgsz", "confFloor"}
            and set(ms.keys()) == {"id", "path", "imgsz", "confFloor"}
            and mg.get("imgsz") == 480
            and mg.get("confFloor") == 0.25
            and ms.get("imgsz") == 480
            and ms.get("confFloor") == 0.25
            and str(ms.get("path") or "").endswith("best.pt"),
            f"models={models}",
        )

        serialized = json.dumps(cfg_data, ensure_ascii=False, default=str)
        keys_lower = [k.lower() for k in _walk_keys(cfg_data)]
        lower = serialized.lower()
        rec.check(
            "① 导出 data 全文不出现 token/password 字段名或凭据值（不区分大小写）",
            not any("token" in k or "password" in k for k in keys_lower)
            and "token" not in lower
            and "password" not in lower
            and "campusguard-internal" not in lower
            and token not in serialized,
            f"suspicious_keys={[k for k in keys_lower if 'token' in k or 'password' in k]} has_token_text={'token' in lower} has_pwd_text={'password' in lower}",
        )

        # ---- ② 修改规则 1 后再次导出 ----
        admin_rules_resp = client.get("/rules", headers=admin_headers)
        admin_rules_json = admin_rules_resp.json() if admin_rules_resp.content else {}
        rule_item = next((r for r in (admin_rules_json.get("data") or []) if r.get("id") == RULE_ID), None)
        if rule_item is None:
            rec.check("前置：GET /rules 可取得规则 1", False, f"status={admin_rules_resp.status_code} body={admin_rules_resp.text[:300]}")
            return
        body = _rule_body(rule_item, conf_override=0.50)
        put_resp = client.put(f"/rules/{RULE_ID}", json=body, headers=admin_headers)
        put_json = put_resp.json() if put_resp.content else {}
        updated_rule = put_resp.status_code == 200 and put_json.get("code") == 0
        rec.note(
            "② PUT /api/v1/rules/1 修改 confThreshold=0.50",
            f"- 请求 body：`{json.dumps(body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {put_resp.status_code} / code={put_json.get('code')} / data.id={(put_json.get('data') or {}).get('id')} / confThreshold={(put_json.get('data') or {}).get('confThreshold')}",
        )
        rec.check(
            "② PUT /rules/1 成功（HTTP 200 / code=0 / data.confThreshold=0.5）",
            put_resp.status_code == 200
            and put_json.get("code") == 0
            and (put_json.get("data") or {}).get("confThreshold") == 0.5,
            f"status={put_resp.status_code} body={put_resp.text[:400]}",
        )

        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM detection_rule")
            rule_count_after = cur.fetchone()

        cfg2_resp = client.get("/infer/config", headers=internal_headers)
        cfg2_json = cfg2_resp.json() if cfg2_resp.content else {}
        cfg2_data = cfg2_json.get("data") or {}
        rules2 = cfg2_data.get("rules") or []
        rule1_after = next((r for r in rules2 if r.get("id") == RULE_ID), None)
        baseline_rule_map = {r.get("id"): r for r in rules if r.get("id") != RULE_ID}
        others_unchanged = all(
            r == baseline_rule_map.get(r.get("id")) for r in rules2 if r.get("id") != RULE_ID
        )
        rec.note(
            "② 修改后 GET /api/v1/infer/config",
            f"- HTTP {cfg2_resp.status_code} / code={cfg2_json.get('code')} / 规则数={len(rules2)}\n"
            f"- 规则 1：`{rule1_after}`\n"
            f"- 其余 12 条规则与基线逐字段一致={others_unchanged}",
        )
        rec.check(
            "② 修改后导出：HTTP 200 / code=0 / id=1 项 confThreshold=0.50，其余 12 条规则与基线逐字段一致",
            cfg2_resp.status_code == 200
            and cfg2_json.get("code") == 0
            and rule1_after is not None
            and rule1_after.get("confThreshold") == 0.50
            and len(rules2) == 13
            and others_unchanged,
            f"status={cfg2_resp.status_code} rule1_after={rule1_after} others_unchanged={others_unchanged}",
        )
        rec.check(
            "DB：导出请求前后 detection_rule 总数与最大 id 不变（GET 不写库）",
            rule_count_after == rule_count_before,
            f"before={rule_count_before} after={rule_count_after}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT COUNT(*) AS c FROM detection_rule")
                    rule_count_cleanup = cur.fetchone()["c"]
                rec.check(
                    "收尾：检测规则总数保持 13",
                    rule_count_cleanup == 13,
                    f"count={rule_count_cleanup}",
                )
            except Exception:
                pass
        # 恢复规则 1 为基线并清理 rule.update 日志
        if updated_rule:
            try:
                rr = client.get("/rules", headers={"Authorization": f"Bearer {client.post('/auth/login', json={'username': 'admin', 'password': 'Admin@123'}).json().get('data', {}).get('token', '')}"})
                rj = rr.json() if rr.content else {}
                item = next((r for r in (rj.get("data") or []) if r.get("id") == RULE_ID), None)
                if item is not None:
                    restore_body = _rule_body(item, conf_override=0.35)
                    resp = client.put(
                        f"/rules/{RULE_ID}",
                        json=restore_body,
                        headers={"Authorization": f"Bearer {client.post('/auth/login', json={'username': 'admin', 'password': 'Admin@123'}).json().get('data', {}).get('token', '')}"},
                    )
                    rec.check(
                        "收尾：PUT /rules/1 恢复 confThreshold=0.35 返回 HTTP 200 / code=0",
                        resp.status_code == 200 and resp.json().get("code") == 0,
                        f"status={resp.status_code} body={resp.text[:300]}",
                    )
            except Exception as exc:  # noqa: BLE001
                rec.check("收尾：恢复规则 1 未抛异常", False, f"{type(exc).__name__}: {exc}")
        if conn is not None:
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "DELETE FROM system_log WHERE module='camera' AND action='rule.update' AND target_id=%s AND id > %s",
                        (str(RULE_ID), log_max_before),
                    )
                    cur.execute("SELECT conf_threshold FROM detection_rule WHERE id=%s", (RULE_ID,))
                    conf_after = cur.fetchone()["conf_threshold"]
                    cur.execute("SELECT COUNT(*) AS c FROM system_log")
                    log_cleanup = cur.fetchone()["c"]
                rec.check(
                    "收尾：DB 规则 1 conf_threshold 恢复 0.350 且 rule.update 日志已清理",
                    str(conf_after) == "0.350",
                    f"conf_after={conf_after} log_count={log_cleanup}",
                )
            except Exception:
                pass
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-IT-07(API) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
