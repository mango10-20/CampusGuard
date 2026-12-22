"""检测任务接口测试（真实打 :8000）：上传/启动/查询/内部领取与完成。

断言来源：openspec/changes/add-task-driven-detection/specs/detection-task/spec.md、
docs/04 §4.x、docs/05 §8。运行：
    D:\\software\\Anaconda3\\envs\\cg-api\\python.exe -m pytest tests\\api\\test_detection_task.py -q
"""

from __future__ import annotations

import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://127.0.0.1:8000/api/v1"
INTERNAL = {"X-Internal-Token": "campusguard-internal-dev-token"}


def _login(client: httpx.Client, username: str = "admin", password: str = "Admin@123") -> dict:
    resp = client.post("/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body.get("code") == 0, body
    return {"Authorization": f"Bearer {body['data']['token']}"}


def _make_mp4(size: int = 1024) -> bytes:
    """最小可识别字节；服务只按扩展名与大小校验，不解析内容。"""
    return b"\x00\x00\x00\x18ftypmp42" + b"\x00" * max(0, size - 12)


def test_upload_and_start_lifecycle():
    """上传建 pending → 启动置 queued → 重复启动 40901 → 列表/详情字段齐全。"""
    with httpx.Client(base_url=BASE, timeout=15.0) as client:
        headers = _login(client)
        # 合法上传
        resp = client.post(
            "/cameras/1/video",
            headers=headers,
            files={"file": ("fake.mp4", _make_mp4(), "video/mp4")},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["status"] == "pending" and data["taskId"] > 0
        assert data["sourcePath"].startswith("uploads/") and data["fileName"].endswith(".mp4")
        task_id = data["taskId"]

        # 启动
        started = client.post(f"/detection-tasks/{task_id}/start", headers=headers)
        assert started.status_code == 200, started.text
        assert started.json()["data"]["status"] == "queued"

        # 重复启动
        dup = client.post(f"/detection-tasks/{task_id}/start", headers=headers)
        assert dup.status_code == 409, dup.text
        assert dup.json()["code"] == 40901 and dup.json()["data"]["status"] == "queued"

        # 详情字段
        detail = client.get(f"/detection-tasks/{task_id}", headers=headers)
        assert detail.status_code == 200, detail.text
        d = detail.json()["data"]
        for key in ("taskId", "cameraId", "cameraCode", "status", "eventCount",
                    "createdAt", "startedAt", "finishedAt", "errorMessage"):
            assert key in d, f"缺少字段 {key}: {d}"

        # 列表按摄像头过滤
        listed = client.get("/detection-tasks", headers=headers, params={"cameraId": 1})
        assert listed.status_code == 200, listed.text
        assert any(t["taskId"] == task_id for t in listed.json()["data"])


def test_upload_validation():
    """空文件、非法扩展名、超限、摄像头不存在分别返回 40001/40401，不建任务。"""
    with httpx.Client(base_url=BASE, timeout=15.0) as client:
        headers = _login(client)
        before = len(client.get("/detection-tasks", headers=headers).json()["data"])

        empty = client.post("/cameras/1/video", headers=headers,
                            files={"file": ("x.mp4", b"", "video/mp4")})
        assert empty.status_code == 400 and empty.json()["code"] == 40001, empty.text

        bad_ext = client.post("/cameras/1/video", headers=headers,
                              files={"file": ("x.exe", _make_mp4(), "application/octet-stream")})
        assert bad_ext.status_code == 400 and bad_ext.json()["code"] == 40001, bad_ext.text

        huge = client.post("/cameras/1/video", headers=headers,
                           files={"file": ("x.mp4", b"\x00" * (50 * 1024 * 1024 + 10), "video/mp4")})
        assert huge.status_code == 400 and huge.json()["code"] == 40001, huge.text

        missing_cam = client.post("/cameras/99999/video", headers=headers,
                                  files={"file": ("x.mp4", _make_mp4(), "video/mp4")})
        assert missing_cam.status_code == 404 and missing_cam.json()["code"] == 40401, missing_cam.text

        after = len(client.get("/detection-tasks", headers=headers).json()["data"])
        assert after == before, "非法上传不应创建任务"


def test_auth_boundaries():
    """未登录 40101；岗位账号无 camera:manage 上传/启动返回 40301，查询只读成功。"""
    with httpx.Client(base_url=BASE, timeout=15.0) as client:
        anon = client.post("/cameras/1/video", files={"file": ("x.mp4", _make_mp4(), "video/mp4")})
        assert anon.status_code == 401 and anon.json()["code"] == 40101, anon.text

        guard = _login(client, "post-lab", "Post@123")
        up = client.post("/cameras/1/video", headers=guard,
                         files={"file": ("x.mp4", _make_mp4(), "video/mp4")})
        assert up.status_code == 403 and up.json()["code"] == 40301, up.text
        read = client.get("/detection-tasks", headers=guard)
        assert read.status_code == 200 and read.json()["code"] == 0, read.text


def test_internal_claim_finish():
    """内部令牌：领取置 running、空队列 data=null、finish 写 eventCount；无令牌 40101。"""
    with httpx.Client(base_url=BASE, timeout=15.0) as client:
        headers = _login(client)
        # 领取是 FIFO，先排空先前测试遗留的 queued 任务，保证领到本用例新建的任务
        for _ in range(20):
            stale = client.get("/infer/tasks/next", headers=INTERNAL).json()["data"]
            if stale is None:
                break
            client.post(f"/infer/tasks/{stale['taskId']}/finish", headers=INTERNAL, json={"eventCount": 0})

        # 建一个可领取任务
        up = client.post("/cameras/1/video", headers=headers,
                         files={"file": ("x.mp4", _make_mp4(), "video/mp4")})
        task_id = up.json()["data"]["taskId"]
        client.post(f"/detection-tasks/{task_id}/start", headers=headers)

        # 无令牌
        no_token = client.get("/infer/tasks/next")
        assert no_token.status_code == 401 and no_token.json()["code"] == 40101, no_token.text

        # 领取
        claimed = client.get("/infer/tasks/next", headers=INTERNAL)
        assert claimed.status_code == 200, claimed.text
        detail = claimed.json()["data"]
        assert detail is not None and detail["taskId"] == task_id
        assert detail["status"] == "running" and detail["cameraCode"] == "CAM-01"
        assert "rules" in detail and "regions" in detail
        for rule in detail["rules"]:
            assert "regionId" in rule and "cameraCode" in rule, f"规则缺字段: {rule}"
            assert rule["cameraCode"] == "CAM-01"
        assert isinstance(detail["regions"], list)

        # finish 0 事件
        done = client.post(f"/infer/tasks/{task_id}/finish", headers=INTERNAL, json={"eventCount": 0})
        assert done.status_code == 200, done.text
        assert done.json()["data"]["status"] == "done"
        assert done.json()["data"]["eventCount"] == 0
        assert done.json()["data"]["finishedAt"] is not None

        # 非法再回执
        again = client.post(f"/infer/tasks/{task_id}/finish", headers=INTERNAL, json={"eventCount": 1})
        assert again.status_code == 409 and again.json()["code"] == 40901, again.text


def test_claim_dispatches_region_snapshot():
    """领取任务下发 regionId/cameraCode 与区域快照；顶点与库当前值一致。"""
    with httpx.Client(base_url=BASE, timeout=15.0) as client:
        headers = _login(client)
        # 库当前值作为断言基准（页面改区域后用例仍成立）
        cam_regions = client.get("/cameras/5/regions", headers=headers).json()["data"]
        region = next((r for r in cam_regions if r["id"] == 2), None)
        assert region is not None, "CAM-05 区域 2 不存在，无法验证区域快照"
        rules = client.get("/rules", headers=headers).json()["data"]
        fire_rule = next((r for r in rules if r.get("cameraId") == 5
                          and r["eventType"] == "fire_lane" and r["regionId"] == 2), None)
        assert fire_rule is not None, "CAM-05 fire_lane 规则未绑定区域 2"

        # 排空遗留 queued 任务
        for _ in range(20):
            stale = client.get("/infer/tasks/next", headers=INTERNAL).json()["data"]
            if stale is None:
                break
            client.post(f"/infer/tasks/{stale['taskId']}/finish", headers=INTERNAL, json={"eventCount": 0})

        up = client.post("/cameras/5/video", headers=headers,
                         files={"file": ("x.mp4", _make_mp4(), "video/mp4")})
        task_id = up.json()["data"]["taskId"]
        client.post(f"/detection-tasks/{task_id}/start", headers=headers)

        claimed = client.get("/infer/tasks/next", headers=INTERNAL)
        assert claimed.status_code == 200, claimed.text
        detail = claimed.json()["data"]
        assert detail is not None and detail["taskId"] == task_id

        rule5 = next((r for r in detail["rules"] if r["id"] == fire_rule["id"]), None)
        assert rule5 is not None, f"未下发 CAM-05 fire_lane 规则: {detail['rules']}"
        assert rule5["regionId"] == 2 and rule5["cameraCode"] == "CAM-05"

        snap = next((r for r in detail["regions"] if r["id"] == 2), None)
        assert snap is not None, f"regions 段缺区域 2: {detail['regions']}"
        assert snap["cameraCode"] == "CAM-05" and snap["points"] == region["points"]
        assert snap["bufferPx"] == region["bufferPx"] and snap["enabled"] is True

        client.post(f"/infer/tasks/{task_id}/finish", headers=INTERNAL, json={"eventCount": 0})
