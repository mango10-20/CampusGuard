r"""TC-14-06 保存后下次判定生效（API/算法集成）：admin 通过 PUT /rules/1 把
CAM-01 的 fire 规则 confThreshold 从 0.35 改为 0.99，运行 vision/infer.py --once
自动同步配置到临时 YAML 并按新阈值判定（不产生 fire 事件），无需手改 YAML。

断言来源：openspec/specs/config-sync/spec.md「配置导出端点与鉴权 / 规则修改后导出反映新值」、
「算法启动拉取与原子落盘 / 页面改规则后一次运行生效」、openspec/specs/camera-config/spec.md、
docs/course/测试用例表.md TC-14-06。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-14-06.py -q
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx
import pymysql
import yaml

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://127.0.0.1:8000/api/v1"
REPORT_DIR = ROOT / "tests" / "reports"
RUN_TS = datetime.now().strftime("%Y%m%d_%H%M%S")
REPORT_PATH = REPORT_DIR / f"run_TC-14-06_{RUN_TS}.md"
TEMP_CONFIG = REPORT_DIR / f"tmp_tc1406_config_{RUN_TS}.yaml"
REPO_CONFIG = ROOT / "vision" / "config.yaml"
VISION_PY = os.environ.get("CG_VISION_PY", r"D:\software\Anaconda3\envs\torch241_cu124\python.exe")
DEFAULT_TOKEN = "campusguard-internal-dev-token"
RULE_ID = 1
NEW_CONF = 0.99
BASE_CONF = 0.35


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
            f"# TC-14-06 执行报告（API/算法集成） {RUN_TS}",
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


def _rule_body(item, conf_override):
    return {
        "cameraId": item["cameraId"],
        "regionId": item.get("regionId"),
        "eventType": item["eventType"],
        "modelType": item.get("modelType"),
        "classNames": item.get("classNames"),
        "confThreshold": conf_override,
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


def test_TC_14_06_rule_threshold_takes_effect_next_run():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-14-06.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=20.0)
    admin_token = ""
    rule_modified = False
    snapshot_cameras = []
    snapshot_cam1 = None
    event_max = 0
    media_max = 0
    log_max = 0
    event_count_before = 0
    media_count_before = 0
    log_count_before = 0
    try:
        rec.check(
            "前置：算法环境 python 与 vision/config.yaml 存在",
            Path(VISION_PY).exists() and REPO_CONFIG.exists(),
            f"VISION_PY={VISION_PY} REPO_CONFIG={REPO_CONFIG.exists()}",
        )
        if not Path(VISION_PY).exists():
            return

        repo_bytes_before = REPO_CONFIG.read_bytes()
        repo_config_obj = yaml.safe_load(repo_bytes_before.decode("utf-8"))
        initial_rule1 = next(r for r in repo_config_obj.get("rules", []) if r.get("id") == RULE_ID)
        rec.check(
            "前置：仓库 vision/config.yaml 中规则 1 confThreshold=0.35（旧值，证明本次运行生效来自同步而非手改）",
            float(initial_rule1.get("confThreshold")) == BASE_CONF,
            f"initial_rule1={initial_rule1}",
        )

        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT id, enabled, status, last_heartbeat FROM camera ORDER BY id")
            snapshot_cameras = cur.fetchall()
            snapshot_cam1 = next(c for c in snapshot_cameras if c["id"] == 1)
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM `event`")
            eb = cur.fetchone()
            event_count_before, event_max = eb["c"], eb["m"]
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM event_media")
            mb = cur.fetchone()
            media_count_before, media_max = mb["c"], mb["m"]
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM system_log")
            lb = cur.fetchone()
            log_count_before, log_max = lb["c"], lb["m"]
            cur.execute("SELECT id, conf_threshold FROM detection_rule WHERE id=%s", (RULE_ID,))
            rule_db_before = cur.fetchone()

        admin_resp = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        admin_json = admin_resp.json() if admin_resp.content else {}
        admin_token = (admin_json.get("data") or {}).get("token") or ""
        admin_headers = {"Authorization": f"Bearer {admin_token}"}
        internal_headers = {"X-Internal-Token": _internal_token()}
        rec.note(
            "前置：admin 登录与基线",
            f"- admin 登录 HTTP {admin_resp.status_code} / code={admin_json.get('code')} / token 非空={bool(admin_token)}\n"
            f"- 规则 1 库值：`{rule_db_before}`；仓库配置规则 1 confThreshold={initial_rule1.get('confThreshold')}\n"
            f"- 摄像头快照：`{snapshot_cameras}`\n"
            f"- event={event_count_before}（max={event_max}）/ event_media={media_count_before}（max={media_max}）/ system_log={log_count_before}（max={log_max}）",
        )
        rec.check(
            "前置：admin 登录成功，规则 1 基线 conf_threshold=0.350，6 路摄像头均 enabled=1",
            admin_resp.status_code == 200
            and admin_json.get("code") == 0
            and len(admin_token) > 0
            and rule_db_before is not None
            and str(rule_db_before["conf_threshold"]) == "0.350"
            and len(snapshot_cameras) == 6
            and all(c["enabled"] == 1 for c in snapshot_cameras),
            f"status={admin_resp.status_code} rule={rule_db_before} cams={snapshot_cameras}",
        )

        # ---- ① GET /rules 取规则 1 并修改 confThreshold=0.99 ----
        rules_resp = client.get("/rules", headers=admin_headers)
        rules_json = rules_resp.json() if rules_resp.content else {}
        rule_item = next((r for r in (rules_json.get("data") or []) if r.get("id") == RULE_ID), None)
        if rule_item is None:
            rec.check("前置：GET /rules 取得规则 1", False, f"status={rules_resp.status_code} body={rules_resp.text[:300]}")
            return

        cfg_before_resp = client.get("/infer/config", headers=internal_headers)
        cfg_before_json = cfg_before_resp.json() if cfg_before_resp.content else {}
        baseline_rules = (cfg_before_json.get("data") or {}).get("rules") or []
        baseline_rule1_cfg = next((r for r in baseline_rules if r.get("id") == RULE_ID), None)
        baseline_rule_map = {r.get("id"): r for r in baseline_rules if r.get("id") != RULE_ID}

        put_body = _rule_body(rule_item, NEW_CONF)
        put_resp = client.put(f"/rules/{RULE_ID}", json=put_body, headers=admin_headers)
        put_json = put_resp.json() if put_resp.content else {}
        put_data = put_json.get("data") or {}
        rule_modified = put_resp.status_code == 200 and put_json.get("code") == 0
        rec.note(
            "① PUT /api/v1/rules/1 修改 confThreshold=0.99",
            f"- 请求 body：`{json.dumps(put_body, ensure_ascii=False)}`\n"
            f"- 响应：HTTP {put_resp.status_code}\n```json\n{json.dumps(put_json, ensure_ascii=False, indent=2)[:1500]}\n```",
        )
        rec.check(
            "① PUT /rules/1：HTTP 200 / code=0 / data.confThreshold=0.99",
            put_resp.status_code == 200 and put_json.get("code") == 0 and put_data.get("confThreshold") == NEW_CONF,
            f"status={put_resp.status_code} body={put_resp.text[:400]}",
        )
        with conn.cursor() as cur:
            cur.execute("SELECT conf_threshold FROM detection_rule WHERE id=%s", (RULE_ID,))
            db_conf_after_put = cur.fetchone()["conf_threshold"]
        rec.check(
            "① DB：detection_rule id=1 conf_threshold=0.990",
            str(db_conf_after_put) == "0.990",
            f"db_conf={db_conf_after_put}",
        )

        # ---- ② 改规则后导出反映新值 ----
        cfg_after_resp = client.get("/infer/config", headers=internal_headers)
        cfg_after_json = cfg_after_resp.json() if cfg_after_resp.content else {}
        rules_after = (cfg_after_json.get("data") or {}).get("rules") or []
        rule1_cfg_after = next((r for r in rules_after if r.get("id") == RULE_ID), None)
        others_unchanged = all(
            r == baseline_rule_map.get(r.get("id")) for r in rules_after if r.get("id") != RULE_ID
        )
        rec.note(
            "② 改规则后 GET /api/v1/infer/config",
            f"- HTTP {cfg_after_resp.status_code} / code={cfg_after_json.get('code')} / 规则数={len(rules_after)}\n"
            f"- 规则 1：`{rule1_cfg_after}`（基线 `{baseline_rule1_cfg}`）\n"
            f"- 其余 12 条与基线一致={others_unchanged}",
        )
        rec.check(
            "② 导出配置：id=1 项 confThreshold=0.99，其余 12 条规则逐字段与基线一致",
            cfg_after_resp.status_code == 200
            and cfg_after_json.get("code") == 0
            and rule1_cfg_after is not None
            and rule1_cfg_after.get("confThreshold") == NEW_CONF
            and len(rules_after) == 13
            and others_unchanged,
            f"status={cfg_after_resp.status_code} rule1={rule1_cfg_after} others={others_unchanged}",
        )

        # ---- ③ 临时置除 CAM-01 外 5 路 enabled=0，复制临时配置并运行 --once ----
        with conn.cursor() as cur:
            cur.execute("UPDATE camera SET enabled=0 WHERE id <> 1")
            cur.execute("UPDATE camera SET enabled=1 WHERE id = 1")
        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        TEMP_CONFIG.write_bytes(repo_bytes_before)
        temp_bytes_before = TEMP_CONFIG.read_bytes()

        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        cmd = [VISION_PY, "vision/infer.py", "--once", "--config", str(TEMP_CONFIG)]
        t0 = time.monotonic()
        proc = subprocess.run(
            cmd,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=420,
            env=env,
        )
        elapsed = round(time.monotonic() - t0, 2)
        combined_log = (proc.stdout or "") + "\n" + (proc.stderr or "")
        temp_bytes_after = TEMP_CONFIG.read_bytes()
        temp_cfg_after = yaml.safe_load(temp_bytes_after.decode("utf-8"))
        temp_rule1 = next(r for r in temp_cfg_after.get("rules", []) if r.get("id") == RULE_ID)
        temp_rule_map = {r.get("id"): r for r in temp_cfg_after.get("rules", []) if r.get("id") != RULE_ID}
        temp_others_unchanged = all(temp_rule_map.get(rid) == baseline_rule_map.get(rid) for rid in baseline_rule_map)
        repo_bytes_after = REPO_CONFIG.read_bytes()

        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM `event`")
            ea = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM event_media")
            ma = cur.fetchone()
            cur.execute(
                "SELECT COUNT(*) AS c FROM `event` WHERE camera_id=1 AND event_type='fire' AND id > %s",
                (event_max,),
            )
            new_fire = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM `event` WHERE id > %s", (event_max,))
            new_events = cur.fetchone()["c"]

        rec.note(
            "③ 运行 vision/infer.py --once（临时配置 + 仅 CAM-01 启用）",
            f"- 命令：`{' '.join(cmd)}`（耗时 {elapsed} 秒）\n"
            f"- 退出码：{proc.returncode}\n"
            f"- 临时配置运行前规则 1 confThreshold=0.35；运行后 `{temp_rule1}`（其余规则一致={temp_others_unchanged}）\n"
            f"- server 段运行前 `{repo_config_obj.get('server')}`；运行后 `{temp_cfg_after.get('server')}`\n"
            f"- 仓库配置逐字节一致={repo_bytes_after == repo_bytes_before}\n"
            f"- 日志尾部：\n```\n{combined_log[-2500:]}\n```",
        )

        rec.check(
            "③ 算法进程退出码 0；日志含「配置同步成功」且不含「配置同步失败」",
            proc.returncode == 0
            and "配置同步成功" in combined_log
            and "配置同步失败" not in combined_log,
            f"rc={proc.returncode} has_success={'配置同步成功' in combined_log} has_fail={'配置同步失败' in combined_log}",
        )
        rec.check(
            "③ 临时配置被同步更新：规则 1 confThreshold=0.99（初始 0.35），其余 12 条与基线一致，server 段保持本地常量",
            float(temp_rule1.get("confThreshold")) == NEW_CONF
            and temp_others_unchanged
            and temp_cfg_after.get("server") == repo_config_obj.get("server"),
            f"temp_rule1={temp_rule1} others={temp_others_unchanged} server={temp_cfg_after.get('server')}",
        )
        rec.check(
            "③ event 总数与最大 id 不变，且无新增 camera_id=1/event_type='fire' 事件（按新阈值 0.99 判定，未产生旧 0.35 下的事件）",
            ea["c"] == event_count_before
            and ea["m"] == event_max
            and ma["c"] == media_count_before
            and ma["m"] == media_max
            and new_fire == 0
            and new_events == 0,
            f"event={event_count_before}/{event_max}->{ea} media={media_count_before}/{media_max}->{ma} new_fire={new_fire} new_events={new_events}",
        )
        rec.check(
            "④ 仓库 vision/config.yaml 内容与运行前逐字节一致（未被本次运行改写）",
            repo_bytes_after == repo_bytes_before,
            f"same={repo_bytes_after == repo_bytes_before}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        # 恢复规则 1 为 0.35 并清理日志
        if admin_token:
            try:
                rr = client.get("/rules", headers={"Authorization": f"Bearer {admin_token}"})
                rj = rr.json() if rr.content else {}
                item = next((r for r in (rj.get("data") or []) if r.get("id") == RULE_ID), None)
                if item is not None and (rule_modified or float(item.get("confThreshold")) != BASE_CONF):
                    resp = client.put(
                        f"/rules/{RULE_ID}",
                        json=_rule_body(item, BASE_CONF),
                        headers={"Authorization": f"Bearer {admin_token}"},
                    )
                    rec.check(
                        "收尾：PUT /rules/1 恢复 confThreshold=0.35 成功（HTTP 200 / code=0）",
                        resp.status_code == 200 and resp.json().get("code") == 0,
                        f"status={resp.status_code} body={resp.text[:300]}",
                    )
            except Exception as exc:  # noqa: BLE001
                rec.check("收尾：恢复规则 1 未抛异常", False, f"{type(exc).__name__}: {exc}")
        if conn is not None:
            try:
                with conn.cursor() as cur:
                    for c in snapshot_cameras:
                        cur.execute(
                            "UPDATE camera SET enabled=%s, status=%s, last_heartbeat=%s WHERE id=%s",
                            (c["enabled"], c["status"], c["last_heartbeat"], c["id"]),
                        )
                    cur.execute(
                        "DELETE FROM system_log WHERE id > %s AND module='camera' AND action IN ('rule.update','camera.toggle')",
                        (log_max,),
                    )
                    cur.execute(
                        "DELETE FROM event_media WHERE event_id IN (SELECT id FROM `event` WHERE id > %s)",
                        (event_max,),
                    )
                    cur.execute("DELETE FROM `event` WHERE id > %s", (event_max,))
                    cur.execute("SELECT conf_threshold FROM detection_rule WHERE id=%s", (RULE_ID,))
                    conf_cleanup = cur.fetchone()["conf_threshold"]
                    cur.execute("SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM `event`")
                    event_cleanup = cur.fetchone()
                    cur.execute("SELECT COUNT(*) AS c FROM event_media")
                    media_cleanup = cur.fetchone()["c"]
                rec.check(
                    "收尾：规则 1 conf_threshold 恢复 0.350、6 路摄像头恢复基线、新增事件/媒体与 rule.update 日志已清理",
                    str(conf_cleanup) == "0.350"
                    and event_cleanup["c"] == event_count_before
                    and event_cleanup["m"] == event_max
                    and media_cleanup == media_count_before,
                    f"conf={conf_cleanup} event={event_cleanup} media={media_cleanup}",
                )
            except Exception:
                pass
            conn.close()
        try:
            if TEMP_CONFIG.exists():
                TEMP_CONFIG.unlink()
            tmp_left = Path(str(TEMP_CONFIG) + ".tmp")
            if tmp_left.exists():
                tmp_left.unlink()
        except Exception:
            pass
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-14-06(API/算法集成) 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
