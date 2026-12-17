r"""TC-IT-05 事件上报鉴权：/api/v1/infer/* 不接收 JWT，仅认 X-Internal-Token + 本机/私网来源。

覆盖：
- 正确令牌 GET /infer/health → 200 / code 0 / status=up / cameras=6；
- 缺失或错误令牌请求 health/config/heartbeat/events → 401 / code 40101 / data null；
- 仅带 admin JWT（Authorization 或 X-Internal-Token）→ 401 / code 40101，不写库；
- 公网来源（进程内 ASGI 客户端 client=("8.8.8.8", 12345)）携带正确令牌请求
  health/config/heartbeat/events → 403 / code 40301 / message「仅允许本机或内网调用」；
- 失败请求与正向 health 请求前后 5 张表总数与最大 id 不变，无测试 eventKey 落库。

断言来源：openspec/specs/detection-ingest/spec.md「内部接口鉴权与来源限制」「健康检查」、
docs/04 §8、tests/CASES.md TC-IT-05。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\api\test_TC-IT-05.py -q
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx
import pymysql

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://127.0.0.1:8000/api/v1"
REPORT_DIR = ROOT / "tests" / "reports"
RUN_TS = datetime.now().strftime("%Y%m%d_%H%M%S")
REPORT_PATH = REPORT_DIR / f"run_TC-IT-05_{RUN_TS}.md"

DEFAULT_INTERNAL_TOKEN = "campusguard-internal-dev-token"
PUBLIC_HOST = "8.8.8.8"
TABLES = ("event", "event_media", "disposal_task", "event_review", "system_log")
EVENT_KEY = "TC-IT-05|AUTH-REJECT|open"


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
    """读取 server/.env 的 INTERNAL_TOKEN，未配置时用开发默认值（与 app.core.config 一致）。"""
    env_file = ROOT / "server" / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("INTERNAL_TOKEN="):
                value = line.split("=", 1)[1].strip()
                if value:
                    return value
    return DEFAULT_INTERNAL_TOKEN


def _table_stats(conn):
    """返回 5 张表的总数与最大 id（无行时最大 id 记 0）。"""
    stats = {}
    with conn.cursor() as cur:
        for table in TABLES:
            cur.execute(f"SELECT COUNT(*) AS c, COALESCE(MAX(id), 0) AS m FROM {table}")
            row = cur.fetchone()
            stats[table] = {"count": int(row["c"]), "max_id": int(row["m"])}
    return stats


async def _asgi_request(method, path, headers=None, json_body=None):
    """进程内 ASGI 请求：client 地址固定为公网 IP，用于验证来源限制（不经过本机回环）。"""
    server_dir = str(ROOT / "server")
    if server_dir not in sys.path:
        sys.path.insert(0, server_dir)
    from app.main import app

    transport = httpx.ASGITransport(app=app, client=(PUBLIC_HOST, 12345))
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver/api/v1") as ac:
        return await ac.request(method, path, headers=headers, json=json_body)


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
            f"# TC-IT-05 执行报告（API） {RUN_TS}",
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


def _json(resp):
    try:
        return resp.json() if resp.content else {}
    except Exception:
        return {}


def test_TC_IT_05_infer_auth():
    rec = Recorder()
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    command = "D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_TC-IT-05.py -q"
    conn = None
    client = httpx.Client(base_url=BASE, timeout=15.0)
    token = _internal_token()
    good_headers = {"X-Internal-Token": token}
    wrong_headers = {"X-Internal-Token": "wrong-internal-token"}
    try:
        conn = pymysql.connect(**_db_config(), cursorclass=pymysql.cursors.DictCursor, autocommit=True)

        # ---- admin 登录取得 JWT，并选取合法摄像头/规则构造上报 body ----
        login_resp = client.post("/auth/login", json={"username": "admin", "password": "Admin@123"})
        login_json = _json(login_resp)
        admin_jwt = _get(login_json, "data", "token")
        rec.note(
            "前置：admin 登录",
            f"- HTTP {login_resp.status_code} code={login_json.get('code')} token={'<len ' + str(len(admin_jwt)) + '>' if isinstance(admin_jwt, str) else admin_jwt}",
        )
        if not rec.check(
            "前置：admin 登录 HTTP 200 / code == 0 / token 非空",
            login_resp.status_code == 200 and login_json.get("code") == 0
            and isinstance(admin_jwt, str) and len(admin_jwt) > 0,
            f"status={login_resp.status_code} body={login_resp.text[:300]}",
        ):
            return

        with conn.cursor() as cur:
            cur.execute(
                "SELECT c.code AS camera_code, r.id AS rule_id, r.event_type AS event_type "
                "FROM detection_rule r JOIN camera c ON c.id = r.camera_id "
                "WHERE r.enabled = 1 AND c.enabled = 1 ORDER BY r.id, c.id LIMIT 1"
            )
            combo = cur.fetchone()
        rec.note("前置：合法摄像头与规则", f"- `{json.dumps(combo, ensure_ascii=False, default=str)}`")
        if not rec.check(
            "前置：存在启用的摄像头与规则组合（cameraCode / ruleId / eventType）",
            combo is not None and combo["camera_code"] and combo["rule_id"] and combo["event_type"],
            f"combo={combo}",
        ):
            return

        event_body = {
            "eventKey": EVENT_KEY,
            "cameraCode": combo["camera_code"],
            "ruleId": int(combo["rule_id"]),
            "eventType": combo["event_type"],
            "state": "open",
            "startTime": "2026-12-17T12:00:00+08:00",
            "eventLevel": "mid",
            "confidence": 0.5,
            "snapshotPath": "snapshots/tc-it-05-reject.jpg",
        }
        heartbeat_body = {"cameraCode": "CAM-01"}

        stats_before = _table_stats(conn)
        rec.note("执行前表统计", f"```json\n{json.dumps(stats_before, ensure_ascii=False, indent=2)}\n```")

        # ================= ① 正确令牌 health 200 =================
        health_ok = client.get("/infer/health", headers=good_headers)
        health_ok_json = _json(health_ok)
        health_data = health_ok_json.get("data") or {}
        rec.note(
            "① 正确令牌请求 /infer/health",
            f"- 响应：HTTP {health_ok.status_code}\n```json\n{json.dumps(health_ok_json, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "① 正确令牌 GET /infer/health：HTTP 200 / code == 0 / message == ok / data 恰好 status/cameras/gpu 三键 / status=up / cameras=6 / gpu 为 null 或字符串",
            health_ok.status_code == 200
            and health_ok_json.get("code") == 0
            and health_ok_json.get("message") == "ok"
            and isinstance(health_data, dict)
            and set(health_data.keys()) == {"status", "cameras", "gpu"}
            and health_data.get("status") == "up"
            and health_data.get("cameras") == 6
            and (health_data.get("gpu") is None or isinstance(health_data.get("gpu"), str)),
            f"status={health_ok.status_code} body={health_ok.text[:500]}",
        )

        # ================= ② 缺失令牌：四个端点均 401/40101 =================
        missing_cases = [
            ("GET", "/infer/health", None, None),
            ("GET", "/infer/config", None, None),
            ("POST", "/infer/heartbeat", None, heartbeat_body),
            ("POST", "/infer/events", None, event_body),
        ]
        missing_results = []
        for method, path, headers, body in missing_cases:
            resp = client.request(method, path, headers=headers, json=body)
            resp_json = _json(resp)
            missing_results.append(
                {
                    "method": method,
                    "path": path,
                    "status": resp.status_code,
                    "code": resp_json.get("code"),
                    "data": resp_json.get("data"),
                    "message": resp_json.get("message"),
                }
            )
        rec.note(
            "② 缺失 X-Internal-Token 的四个端点响应",
            f"```json\n{json.dumps(missing_results, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "② 缺失令牌请求 health/config/heartbeat/events 全部 HTTP 401 / code == 40101 / data == null",
            len(missing_results) == 4
            and all(
                r["status"] == 401 and r["code"] == 40101 and r["data"] is None
                for r in missing_results
            ),
            f"results={missing_results}",
        )

        # ================= ③ 错误令牌：health 与 events 均 401/40101 =================
        wrong_health = client.get("/infer/health", headers=wrong_headers)
        wrong_health_json = _json(wrong_health)
        wrong_events = client.post("/infer/events", headers=wrong_headers, json=event_body)
        wrong_events_json = _json(wrong_events)
        rec.note(
            "③ 错误 X-Internal-Token 响应",
            f"- health：HTTP {wrong_health.status_code} body=`{json.dumps(wrong_health_json, ensure_ascii=False)}`\n"
            f"- events：HTTP {wrong_events.status_code} body=`{json.dumps(wrong_events_json, ensure_ascii=False)}`",
        )
        rec.check(
            "③ 错误令牌请求 health 与 events：均 HTTP 401 / code == 40101 / data == null",
            wrong_health.status_code == 401
            and wrong_health_json.get("code") == 40101
            and wrong_health_json.get("data") is None
            and wrong_events.status_code == 401
            and wrong_events_json.get("code") == 40101
            and wrong_events_json.get("data") is None,
            f"health={wrong_health.status_code}/{wrong_health_json.get('code')} "
            f"events={wrong_events.status_code}/{wrong_events_json.get('code')}",
        )

        # ================= ④ 不接受 JWT =================
        jwt_only_headers = {"Authorization": f"Bearer {admin_jwt}"}
        jwt_health = client.get("/infer/health", headers=jwt_only_headers)
        jwt_health_json = _json(jwt_health)
        jwt_events = client.post("/infer/events", headers=jwt_only_headers, json=event_body)
        jwt_events_json = _json(jwt_events)
        jwt_as_internal = client.get("/infer/health", headers={"X-Internal-Token": admin_jwt})
        jwt_as_internal_json = _json(jwt_as_internal)
        rec.note(
            "④ 仅带 JWT / 把 JWT 当内部令牌的响应",
            f"- health（仅 Authorization Bearer）：HTTP {jwt_health.status_code} body=`{json.dumps(jwt_health_json, ensure_ascii=False)}`\n"
            f"- events（仅 Authorization Bearer）：HTTP {jwt_events.status_code} body=`{json.dumps(jwt_events_json, ensure_ascii=False)}`\n"
            f"- health（X-Internal-Token=JWT）：HTTP {jwt_as_internal.status_code} body=`{json.dumps(jwt_as_internal_json, ensure_ascii=False)}`",
        )
        rec.check(
            "④ 仅带 admin JWT（Authorization Bearer）请求 health 与 events：均 HTTP 401 / code == 40101 / data == null",
            jwt_health.status_code == 401
            and jwt_health_json.get("code") == 40101
            and jwt_health_json.get("data") is None
            and jwt_events.status_code == 401
            and jwt_events_json.get("code") == 40101
            and jwt_events_json.get("data") is None,
            f"health={jwt_health.status_code}/{jwt_health_json.get('code')} "
            f"events={jwt_events.status_code}/{jwt_events_json.get('code')}",
        )
        rec.check(
            "④ 把 admin JWT 放进 X-Internal-Token 请求 health：HTTP 401 / code == 40101 / data == null",
            jwt_as_internal.status_code == 401
            and jwt_as_internal_json.get("code") == 40101
            and jwt_as_internal_json.get("data") is None,
            f"status={jwt_as_internal.status_code} body={jwt_as_internal.text[:300]}",
        )

        mixed_health = client.get(
            "/infer/health",
            headers={"X-Internal-Token": token, "Authorization": "Bearer invalid.jwt.value"},
        )
        mixed_health_json = _json(mixed_health)
        rec.check(
            "④ 正确 X-Internal-Token + 非法 Authorization Bearer 请求 health：HTTP 200 / code == 0（JWT 不参与鉴权）",
            mixed_health.status_code == 200
            and mixed_health_json.get("code") == 0,
            f"status={mixed_health.status_code} body={mixed_health.text[:300]}",
        )

        # ================= ⑤ 公网来源：403/40301 =================
        public_cases = [
            ("GET", "/infer/health", good_headers, None),
            ("GET", "/infer/config", good_headers, None),
            ("POST", "/infer/heartbeat", good_headers, heartbeat_body),
            ("POST", "/infer/events", good_headers, event_body),
            ("POST", "/infer/events", None, event_body),
        ]
        public_results = []
        for method, path, headers, body in public_cases:
            resp = asyncio.run(_asgi_request(method, path, headers=headers, json_body=body))
            resp_json = _json(resp)
            public_results.append(
                {
                    "method": method,
                    "path": path,
                    "with_token": headers is not None,
                    "status": resp.status_code,
                    "code": resp_json.get("code"),
                    "message": resp_json.get("message"),
                }
            )
        rec.note(
            "⑤ 公网来源（8.8.8.8）请求 /infer/* 的响应",
            f"```json\n{json.dumps(public_results, ensure_ascii=False, indent=2)}\n```",
        )
        rec.check(
            "⑤ 公网来源携带正确令牌请求 health/config/heartbeat/events：均 HTTP 403 / code == 40301 / message == 仅允许本机或内网调用",
            len(public_results) == 5
            and all(
                r["status"] == 403
                and r["code"] == 40301
                and r["message"] == "仅允许本机或内网调用"
                for r in public_results[:4]
            ),
            f"results={public_results[:4]}",
        )
        rec.check(
            "⑤ 公网来源不带令牌请求 events 同样 HTTP 403 / code == 40301 / message == 仅允许本机或内网调用",
            public_results[4]["status"] == 403
            and public_results[4]["code"] == 40301
            and public_results[4]["message"] == "仅允许本机或内网调用",
            f"result={public_results[4]}",
        )

        # ================= 数据库断言：前后一致、无测试 eventKey =================
        stats_after = _table_stats(conn)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM event WHERE event_key = %s", (EVENT_KEY,))
            key_count = int(cur.fetchone()["c"])
            cur.execute("SELECT event_key, COUNT(*) AS c FROM event GROUP BY event_key HAVING event_key = %s", (EVENT_KEY,))
            key_rows = cur.fetchall()
        rec.note(
            "执行后表统计与测试 eventKey 检查",
            f"```json\n{json.dumps(stats_after, ensure_ascii=False, indent=2)}\n```\n"
            f"- eventKey=`{EVENT_KEY}` 事件行数：{key_count}，查询行=`{json.dumps(key_rows, ensure_ascii=False, default=str)}`",
        )
        rec.check(
            "数据库：全部请求前后 event/event_media/disposal_task/event_review/system_log 的总数与最大 id 均不变",
            stats_after == stats_before,
            f"before={stats_before} after={stats_after}",
        )
        rec.check(
            "数据库：不存在测试 eventKey 的事件行（event_key 未写入）",
            key_count == 0 and len(key_rows) == 0,
            f"key_count={key_count} rows={key_rows}",
        )
    except Exception as exc:  # noqa: BLE001
        rec.check("执行未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            conn.close()
        client.close()
        ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec.write(command, started, ended)

    assert rec.failed == 0, f"TC-IT-05 有 {rec.failed} 项断言失败，详见 {REPORT_PATH}"
