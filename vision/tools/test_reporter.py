"""Vision Reporter 离线队列/重试与载荷字段单元测试（本地假 HTTP 服务，不依赖业务后端）。

运行：
    D:\\software\\Anaconda3\\envs\\torch241_cu124\\python.exe vision\\tools\\test_reporter.py
"""

import json
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "yolov8"))
import infer  # noqa: E402
from rules import RuleEvent  # noqa: E402

TZ = timezone(timedelta(hours=8))
passed = failed = 0


def check(name, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"PASS {name}")
    else:
        failed += 1
        print(f"FAIL {name} {extra}")


state = {"fail_posts": 0, "accepted": [], "all_posts": [], "token": None}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _json(self, status, obj):
        raw = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/api/v1/infer/health":
            state["token"] = self.headers.get("X-Internal-Token")
            self._json(200, {"code": 0, "message": "ok", "data": {"status": "up", "cameras": 6, "gpu": None}})
        else:
            self._json(404, {"code": 40401, "message": "not found", "data": None})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
        state["token"] = self.headers.get("X-Internal-Token")
        state["all_posts"].append(body)
        if state["fail_posts"] > 0:
            state["fail_posts"] -= 1
            self._json(503, {"code": 50001, "message": "busy", "data": None})
            return
        state["accepted"].append(body)
        self._json(200, {"code": 0, "message": "ok", "data": {"eventId": 1, "eventNo": "AL-20261216-0001", "created": True}})


server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
base_url = f"http://127.0.0.1:{server.server_address[1]}"

try:
    # 1. 健康检查
    r = infer.Reporter({"baseUrl": base_url, "tokenEnv": "TEST_INTERNAL_TOKEN", "defaultToken": "tok-123", "requestTimeoutSec": 1})
    check("health: 成功返回 True 且带令牌", r.health() is True and state["token"] == "tok-123", str(state["token"]))

    # 2. 失败后按原顺序重试（open -> update -> close）
    state["fail_posts"] = 2
    state["accepted"].clear()
    payloads = [{"seq": i, "eventKey": "K", "state": ["open", "update", "close"][i]} for i in range(3)]
    for p in payloads:
        r.enqueue(p)
    check("retry: 失败后载荷留在队列不阻塞", len(r.pending) == 3, f"pending={len(r.pending)}")
    state["fail_posts"] = 0
    r.next_retry_at = 0
    r.flush()
    check("retry: 恢复后按序补齐且队列清空", [p["seq"] for p in state["accepted"]] == [0, 1, 2] and len(r.pending) == 0 and state["token"] == "tok-123", f"accepted={[p['seq'] for p in state['accepted']]} pending={len(r.pending)}")
    check("retry: 发送请求头 X-Internal-Token", all(p["eventKey"] == "K" for p in state["accepted"]))

    # 3. 队列上限 50：超过后丢弃最旧
    state["fail_posts"] = 1000
    state["accepted"].clear()
    r2 = infer.Reporter({"baseUrl": base_url, "tokenEnv": "TEST_INTERNAL_TOKEN", "defaultToken": "tok-123", "requestTimeoutSec": 0.3}, max_queue=50)
    for i in range(55):
        r2.enqueue({"seq": i, "eventKey": f"Q{i}", "state": "open"})
    seqs = [p["seq"] for p in r2.pending]
    check("queue: 上限 50 丢弃最旧 5 条", len(r2.pending) == 50 and seqs[0] == 5 and seqs[-1] == 54, f"len={len(r2.pending)} head={seqs[0] if seqs else None} tail={seqs[-1] if seqs else None}")
    state["fail_posts"] = 0
    r2.next_retry_at = 0
    r2.flush()
    check("queue: 恢复后依次补发剩余 50 条", len(r2.pending) == 0 and len(state["accepted"]) == 50 and state["accepted"][0]["seq"] == 5 and state["accepted"][-1]["seq"] == 54, f"accepted={len(state['accepted'])}")

    # 4. build_payload 字段与时间格式
    rt = infer.VisionRuntime.__new__(infer.VisionRuntime)
    rt.rule_lookup = {("CAM-01", 1): {"regionId": None, "modelType": "special"}}
    rt.model_ids = {"general": 1, "special": 2}
    start = datetime(2026, 12, 16, 12, 0, 0, tzinfo=TZ)
    ev_open = RuleEvent(
        state="open", camera_code="CAM-01", rule_id=1, event_key="CAM-01|1|fire|B0-14-6",
        event_type="fire", event_level="high", target_id="B0-14-6",
        start_dt=start, end_dt=None, duration_sec=2, confidence=0.813,
        bbox=(200.0, 100.0, 360.0, 260.0), video_start_sec=2.0,
    )
    p_open = rt.build_payload(ev_open, "snapshots/a.jpg", None)
    expected_keys = {
        "eventKey", "cameraCode", "ruleId", "regionId", "modelVersionId", "eventType", "eventLevel",
        "targetId", "state", "startTime", "endTime", "durationSec", "confidence", "bbox",
        "snapshotPath", "clipPath", "cameraOnline",
    }
    check("payload: 17 个字段齐全", set(p_open.keys()) == expected_keys, f"missing={expected_keys - set(p_open.keys())} extra={set(p_open.keys()) - expected_keys}")
    check("payload: open 字段值/bbox/时间/snapshotPath 正确", p_open["state"] == "open" and p_open["startTime"] == "2026-12-16T12:00:00+08:00" and p_open["endTime"] is None and p_open["bbox"] == [200.0, 100.0, 160.0, 160.0] and p_open["snapshotPath"] == "snapshots/a.jpg" and p_open["clipPath"] is None and p_open["modelVersionId"] == 2 and p_open["cameraOnline"] is True, json.dumps(p_open, ensure_ascii=False))
    ev_close = RuleEvent(
        state="close", camera_code="CAM-01", rule_id=1, event_key="CAM-01|1|fire|B0-14-6",
        event_type="fire", event_level="high", target_id="B0-14-6",
        start_dt=start, end_dt=start + timedelta(seconds=5), duration_sec=4, confidence=0.784,
        bbox=(200.0, 100.0, 360.0, 260.0), video_start_sec=2.0,
    )
    p_close = rt.build_payload(ev_close, None, "clips/a.mp4")
    check("payload: close 带 endTime/clipPath 且不带 open snapshotPath", p_close["endTime"] == "2026-12-16T12:00:05+08:00" and p_close["clipPath"] == "clips/a.mp4" and p_close["snapshotPath"] is None, json.dumps(p_close, ensure_ascii=False))
finally:
    server.shutdown()

print(f"\nTOTAL {passed} passed, {failed} failed")
sys.exit(0 if failed == 0 else 1)
