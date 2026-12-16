"""CampusGuard 算法检测服务：读本地检测版视频 → 双模型推理 → 规则判定 → 生成截图/片段 → 上报业务服务。

用法（仓库根目录，算法环境 torch241_cu124）：
    D:\\software\\Anaconda3\\envs\\torch241_cu124\\python.exe vision\\infer.py            # 常驻循环，按 5fps 节拍
    D:\\software\\Anaconda3\\envs\\torch241_cu124\\python.exe vision\\infer.py --once     # 处理一遍启用的视频后退出
    ... --config vision/config.yaml

说明：
- 不连数据库、不判权限；只 POST 到业务服务 /api/v1/infer/events（X-Internal-Token）。
- 不上传帧、不做多路推流；事件开始时保存 854x480 JPEG 快照，结束时从原始素材截 10 秒 H.264 片段。
- 业务服务不可用时载荷进入内存队列（最多 50 条，丢最旧）按序重试。
"""
from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
import time
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import cv2
import imageio_ffmpeg
import requests
import yaml

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(ROOT / "yolov8"))  # 使用本仓库 ultralytics 源码（必须在 import ultralytics 之前）
from ultralytics import YOLO  # noqa: E402
from rules import Detection, RuleEngine, RuleEvent  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("vision.infer")

STATIC_DIR = ROOT / "static"
SNAPSHOT_DIR = STATIC_DIR / "snapshots"
CLIP_DIR = STATIC_DIR / "clips"
MODEL_QUEUE_MAX = 50  # 上报失败队列上限


# ------------------------------------------------------------------ 配置与校验
def resolve_path(value: str | None) -> Path:
    """相对仓库根解析配置中的路径。"""
    if not value:
        return ROOT
    p = Path(value)
    return p if p.is_absolute() else (ROOT / p)


def load_config(path: Path) -> dict:
    if not path.exists():
        raise SystemExit(f"配置文件不存在：{path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise SystemExit(f"配置文件解析失败：{path}（{exc}）")
    if not isinstance(data, dict):
        raise SystemExit(f"配置文件格式错误（应为 YAML 映射）：{path}")
    for section in ("server", "models", "cameras", "regions", "rules"):
        if section not in data:
            raise SystemExit(f"配置文件缺少段：{section}")
    for key in ("general", "special"):
        model = data["models"].get(key)
        if not isinstance(model, dict) or not model.get("path"):
            raise SystemExit(f"配置文件缺少 models.{key}.path")
        weight_path = resolve_path(model["path"])
        if not weight_path.is_file():
            raise SystemExit(f"模型权重文件缺失：{weight_path}")
    if not data["cameras"]:
        raise SystemExit("配置文件 cameras 为空")
    cam_codes = {c["code"] for c in data["cameras"]}
    region_ids = {int(r["id"]) for r in data["regions"]}
    for rule in data["rules"]:
        if rule.get("cameraCode") not in cam_codes:
            raise SystemExit(f"规则 {rule.get('id')} 引用了不存在的摄像头：{rule.get('cameraCode')}")
        if rule.get("regionId") is not None and int(rule["regionId"]) not in region_ids:
            raise SystemExit(f"规则 {rule.get('id')} 引用了不存在的检测区域：{rule.get('regionId')}")
        if not rule.get("classNames"):
            raise SystemExit(f"规则 {rule.get('id')} 缺少 classNames")
    return data


CONFIG_SECTIONS = ("server", "models", "cameras", "regions", "rules")


def sync_config(path: Path, reporter: "Reporter", base_config: dict) -> bool:
    """拉取业务配置，校验五段后原子覆盖本地 YAML；任何失败都保留原文件。"""
    data = reporter.fetch_config()
    if data is None:
        log.warning("配置同步失败，继续使用本地配置：%s", path)
        return False
    missing = [section for section in CONFIG_SECTIONS if section not in data]
    if missing:
        log.warning("配置同步失败：返回内容缺少段 %s，继续使用本地配置", "、".join(missing))
        return False
    models = data.get("models")
    if not isinstance(models, dict) or not all(
        isinstance(models.get(key), dict) and models[key].get("path") for key in ("general", "special")
    ):
        log.warning("配置同步失败：models 缺少模型路径，继续使用本地配置")
        return False
    merged = dict(base_config)
    merged.update(data)
    # server 段含令牌环境变量名等本地常量，不从业务服务写入文件
    merged["server"] = dict(base_config["server"])
    try:
        target = path if path.is_absolute() else (ROOT / path)
        temp = target.with_name(target.name + ".tmp")
        temp.write_text(yaml.safe_dump(merged, sort_keys=False, allow_unicode=True), encoding="utf-8")
        os.replace(temp, target)
        log.info(
            "配置同步成功：%s（摄像头 %s 路 / 检测区域 %s 个 / 规则 %s 条）",
            target, len(data["cameras"]), len(data["regions"]), len(data["rules"]),
        )
        return True
    except Exception as exc:
        log.warning("配置同步失败：写入 %s 异常：%s，继续使用本地配置", path, exc)
        return False


# ------------------------------------------------------------------ 上报与离线队列
class Reporter:
    """算法 → 业务服务的 HTTP 客户端：健康检查、事件上报、失败队列与顺序重试。"""

    def __init__(self, server_cfg: dict, max_queue: int = MODEL_QUEUE_MAX):
        self.base_url = str(server_cfg.get("baseUrl", "http://127.0.0.1:8000")).rstrip("/")
        token_env = server_cfg.get("tokenEnv", "INTERNAL_TOKEN")
        default_token = server_cfg.get("defaultToken", "campusguard-internal-dev-token")
        self.token = os.getenv(token_env) or default_token
        self.timeout = float(server_cfg.get("requestTimeoutSec", 2))
        self.health_retry = float(server_cfg.get("healthRetrySec", 3))
        self.pending: deque[dict] = deque()
        self.max_queue = max_queue
        self.next_retry_at = 0.0
        self._last_err_log = 0.0
        self.total_sent = 0

    def _headers(self) -> dict:
        return {"X-Internal-Token": self.token, "Content-Type": "application/json"}

    def health(self) -> bool:
        """GET /api/v1/infer/health；网络错误/非 200/code!=0 均返回 False。"""
        try:
            resp = requests.get(f"{self.base_url}/api/v1/infer/health", headers=self._headers(), timeout=self.timeout)
            if resp.status_code != 200:
                return False
            body = resp.json()
            return body.get("code") == 0 and (body.get("data") or {}).get("status") == "up"
        except Exception:
            return False

    def wait_health(self) -> None:
        """启动探活：每 health_retry 秒重试一次，直到业务服务就绪。"""
        while True:
            if self.health():
                log.info("业务服务健康检查通过：%s", self.base_url)
                return
            log.warning("业务服务未就绪，%s 秒后重试健康检查：%s", self.health_retry, self.base_url)
            time.sleep(self.health_retry)

    def fetch_config(self) -> dict | None:
        """GET /api/v1/infer/config：失败返回 None，由调用方保留本地配置。"""
        try:
            resp = requests.get(
                f"{self.base_url}/api/v1/infer/config", headers=self._headers(), timeout=self.timeout
            )
            if resp.status_code != 200:
                log.warning("配置同步失败：HTTP %s %s", resp.status_code, resp.text[:120])
                return None
            body = resp.json()
            if body.get("code") != 0:
                log.warning("配置同步失败：业务错误 code=%s message=%s", body.get("code"), body.get("message"))
                return None
            return body.get("data") or None
        except Exception as exc:
            log.warning("配置同步失败：%s", exc)
            return None

    def heartbeat(self, camera_code: str) -> bool:
        """POST /infer/heartbeat：失败只记日志，不进事件离线队列、不影响推理。"""
        try:
            resp = requests.post(
                f"{self.base_url}/api/v1/infer/heartbeat",
                headers=self._headers(),
                json={"cameraCode": camera_code},
                timeout=self.timeout,
            )
            if resp.status_code == 200 and resp.json().get("code") == 0:
                return True
            log.warning("摄像头 %s 心跳上报失败：HTTP %s %s", camera_code, resp.status_code, resp.text[:120])
            return False
        except Exception as exc:
            log.warning("摄像头 %s 心跳上报失败：%s", camera_code, exc)
            return False

    def _post_one(self, payload: dict) -> bool:
        try:
            resp = requests.post(
                f"{self.base_url}/api/v1/infer/events",
                headers=self._headers(),
                json=payload,
                timeout=self.timeout,
            )
            if resp.status_code != 200:
                self._log_failure(f"HTTP {resp.status_code}: {resp.text[:120]}")
                return False
            body = resp.json()
            if body.get("code") == 0:
                return True
            self._log_failure(f"业务错误 code={body.get('code')} {body.get('message')}")
            return False
        except Exception as exc:
            self._log_failure(str(exc))
            return False

    def _log_failure(self, message: str) -> None:
        now = time.time()
        if now - self._last_err_log >= 5.0:
            self._last_err_log = now
            log.warning("上报失败，进入重试队列（待发 %s 条）：%s", len(self.pending), message[:200])

    def enqueue(self, payload: dict) -> None:
        """把载荷放入队列并尝试发送；队列满时丢弃最旧一条并警告。"""
        if len(self.pending) >= self.max_queue:
            dropped = self.pending.popleft()
            log.warning("待发队列已满（%s 条），丢弃最旧事件 %s", self.max_queue, dropped.get("eventKey"))
        self.pending.append(payload)
        self.flush()

    def flush(self, deadline_ts: float | None = None) -> int:
        """按原顺序发送队列；失败即停并在下轮重试。有 deadline 时在其前循环重试。"""
        sent = 0
        now = time.time()
        if deadline_ts is None and now < self.next_retry_at:
            return 0
        while self.pending:
            payload = self.pending[0]
            ok = self._post_one(payload)
            if ok:
                self.pending.popleft()
                sent += 1
                self.total_sent += 1
                self.next_retry_at = 0.0
                continue
            self.next_retry_at = time.time() + 1.0
            if deadline_ts is None:
                break
            if time.time() + 0.5 >= deadline_ts:
                break
            time.sleep(0.5)
        if deadline_ts is not None and self.pending:
            self.next_retry_at = 0.0
        return sent


# ------------------------------------------------------------------ 媒体生成
def media_basename(ev: RuleEvent) -> str:
    import re

    epoch_ms = int(ev.start_dt.timestamp() * 1000)
    target = re.sub(r"[^A-Za-z0-9-]", "_", ev.target_id or "target")
    return f"{ev.camera_code.lower()}-{ev.rule_id}-{target}-{epoch_ms}"


def save_snapshot(ev: RuleEvent, frame: Any) -> str | None:
    """保存 854x480 JPEG 到 static/snapshots，返回相对 static/ 的路径；失败返回 None。"""
    if frame is None:
        log.warning("事件 %s 无可用快照帧", ev.event_key)
        return None
    try:
        SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
        name = f"{media_basename(ev)}.jpg"
        target = SNAPSHOT_DIR / name
        ok = cv2.imwrite(str(target), frame, [cv2.IMWRITE_JPEG_QUALITY, 90])
        if not ok or not target.is_file() or target.stat().st_size == 0:
            log.warning("快照写入失败：%s", target)
            return None
        return f"snapshots/{name}"
    except Exception as exc:
        log.warning("快照生成异常 %s：%s", ev.event_key, exc)
        return None


def _video_duration(path: Path) -> float:
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        cap.release()
        return 0.0
    fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
    frames = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0
    cap.release()
    if fps <= 0 or frames <= 0:
        return 0.0
    return float(frames / fps)


def save_clip(ev: RuleEvent, source_path: Path) -> str | None:
    """关闭事件时从原始素材截取事件开始前 3s 起最长 10s 片段到 static/clips。

    先尝试 -c copy（流拷贝）；失败或时长异常时回退 libx264 重编码。失败仅警告并返回 None。
    """
    if not source_path.is_file():
        log.warning("原始素材缺失，无法生成片段 %s：%s", ev.event_key, source_path)
        return None
    try:
        CLIP_DIR.mkdir(parents=True, exist_ok=True)
        name = f"{media_basename(ev)}.mp4"
        target = CLIP_DIR / name
        if target.exists():
            target.unlink()
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        clip_start = max(0.0, float(ev.video_start_sec or 0.0) - 3.0)
        base_cmd = [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{clip_start:.3f}", "-i", str(source_path), "-t", "10", "-an",
        ]
        attempts = [
            base_cmd + ["-c", "copy", "-movflags", "+faststart", str(target)],
            base_cmd + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(target)],
        ]
        for attempt in attempts:
            try:
                proc = subprocess.run(attempt, capture_output=True, timeout=60)
            except Exception as exc:
                log.warning("片段裁剪命令异常 %s：%s", ev.event_key, exc)
                continue
            if proc.returncode != 0 or not target.is_file() or target.stat().st_size == 0:
                continue
            duration = _video_duration(target)
            if 0.0 < duration <= 10.5:
                return f"clips/{name}"
            log.warning("片段时长异常 %.2fs（%s），尝试回退重编码", duration, ev.event_key)
            try:
                target.unlink()
            except OSError:
                pass
        log.warning("片段生成失败，close 上报将不带片段：%s", ev.event_key)
        return None
    except Exception as exc:
        log.warning("片段生成异常 %s：%s", ev.event_key, exc)
        return None


# ------------------------------------------------------------------ 推理运行时
class VisionRuntime:
    """配置/模型加载、逐帧推理解析、事件处理与上报组装。"""

    def __init__(self, config: dict):
        self.config = config
        self.reporter = Reporter(config["server"])
        self.engine = RuleEngine(config)
        self.cameras = {c["code"]: c for c in config["cameras"]}
        self.rule_lookup = {(r["cameraCode"], int(r["id"])): r for r in config["rules"]}
        self.model_ids = {k: int(v.get("id", 0)) for k, v in config["models"].items()}
        self.models: dict[str, YOLO] = {}
        self.model_cfgs: dict[str, dict] = config["models"]
        for key in ("general", "special"):
            path = resolve_path(self.model_cfgs[key]["path"])
            log.info("加载 %s 模型：%s", key, path)
            self.models[key] = YOLO(str(path))
        self.last_frames: dict[str, Any] = {}
        self.snapshot_paths: dict[str, str] = {}  # eventKey -> snapshotPath（open 时生成）
        self.heartbeat_interval_sec = 30.0

    def heartbeat_all(self) -> None:
        """向所有启用摄像头上报一次心跳；停用路跳过，失败只记日志。"""
        for camera in self.cameras.values():
            if camera.get("enabled", True):
                self.reporter.heartbeat(camera["code"])

    # ---------- 推理 ----------
    def pred_to_detections(self, result) -> list[Detection]:
        dets: list[Detection] = []
        for box in result.boxes:
            name = result.names[int(box.cls)]
            conf = float(box.conf)
            xyxy = tuple(float(v) for v in box.xyxy[0])
            dets.append(Detection(cls_name=name, conf=conf, bbox=xyxy))
        return dets

    def infer_batch(self, frames: list[Any]) -> tuple[list[list[Detection]], list[list[Detection]]] | None:
        """一次模型调用串行过通用 + 专项模型（imgsz/confFloor 取配置），失败重试一次。"""
        general_cfg, special_cfg = self.model_cfgs["general"], self.model_cfgs["special"]
        for attempt in range(2):
            try:
                gen_res = self.models["general"].predict(
                    frames, imgsz=int(general_cfg.get("imgsz", 480)),
                    conf=float(general_cfg.get("confFloor", 0.25)), verbose=False,
                )
                spec_res = self.models["special"].predict(
                    frames, imgsz=int(special_cfg.get("imgsz", 480)),
                    conf=float(special_cfg.get("confFloor", 0.25)), verbose=False,
                )
                return (
                    [self.pred_to_detections(r) for r in gen_res],
                    [self.pred_to_detections(r) for r in spec_res],
                )
            except Exception as exc:
                log.warning("模型批推理失败（第 %s 次）：%s", attempt + 1, exc)
        return None

    def process_tick(
        self,
        tick_items: list[tuple[str, Any]],
        t: float,
        now_dt: datetime,
        video_times: dict[str, float],
    ) -> list[RuleEvent]:
        """处理同一时刻各摄像头的新帧：每批 ≤4 帧过双模型，再按路喂入规则引擎。"""
        all_events: list[RuleEvent] = []
        for cam_code, frame in tick_items:
            self.last_frames[cam_code] = frame
        for start in range(0, len(tick_items), 4):
            batch = tick_items[start:start + 4]
            frames = [f for _, f in batch]
            result = self.infer_batch(frames)
            if result is None:
                gen_list = [[] for _ in batch]
                spec_list = [[] for _ in batch]
            else:
                gen_list, spec_list = result
            for idx, (cam_code, _frame) in enumerate(batch):
                events = self.engine.process_frame(
                    cam_code, t, now_dt, video_times.get(cam_code, t),
                    {"general": gen_list[idx], "special": spec_list[idx]},
                )
                all_events.extend(events)
                self.handle_events(events, cam_code)
        return all_events

    # ---------- 事件载荷与媒体 ----------
    def build_payload(self, ev: RuleEvent, snapshot_path: str | None, clip_path: str | None) -> dict:
        rule = self.rule_lookup.get((ev.camera_code, ev.rule_id), {})
        bbox_xywh = None
        if ev.bbox is not None:
            x1, y1, x2, y2 = ev.bbox
            bbox_xywh = [round(x1, 1), round(y1, 1), round(x2 - x1, 1), round(y2 - y1, 1)]
        model_type = rule.get("modelType", "general")
        return {
            "eventKey": ev.event_key,
            "cameraCode": ev.camera_code,
            "ruleId": ev.rule_id,
            "regionId": rule.get("regionId"),
            "modelVersionId": self.model_ids.get(model_type),
            "eventType": ev.event_type,
            "eventLevel": ev.event_level,
            "targetId": ev.target_id,
            "state": ev.state,
            "startTime": ev.start_dt.isoformat(timespec="seconds"),
            "endTime": ev.end_dt.isoformat(timespec="seconds") if ev.end_dt is not None else None,
            "durationSec": int(ev.duration_sec),
            "confidence": round(float(ev.confidence), 3) if ev.confidence is not None else None,
            "bbox": bbox_xywh,
            "snapshotPath": snapshot_path if ev.state == "open" else None,
            "clipPath": clip_path if ev.state == "close" else None,
            "cameraOnline": True,
        }

    def handle_events(self, events: list[RuleEvent], cam_code: str) -> list[dict]:
        """open 生成快照；close 生成片段；组装载荷并进入上报队列。"""
        payloads: list[dict] = []
        for ev in events:
            snapshot_path = None
            clip_path = None
            if ev.state == "open":
                snapshot_path = save_snapshot(ev, self.last_frames.get(cam_code))
                if snapshot_path:
                    self.snapshot_paths[ev.event_key] = snapshot_path
            elif ev.state == "close":
                snapshot_path = self.snapshot_paths.pop(ev.event_key, None)
                source_path = resolve_path(self.cameras.get(cam_code, {}).get("source"))
                clip_path = save_clip(ev, source_path)
            payload = self.build_payload(ev, snapshot_path, clip_path)
            self.reporter.enqueue(payload)
            payloads.append(payload)
        return payloads


# ------------------------------------------------------------------ 运行循环
def open_captures(config: dict) -> dict[str, dict]:
    """打开启用的摄像头视频文件，建立读帧上下文，按摄像头 fps 记录帧数。"""
    captures: dict[str, dict] = {}
    for cam in config["cameras"]:
        code = cam["code"]
        if not cam.get("enabled", True):
            log.info("摄像头 %s 已停用，跳过", code)
            continue
        detect_path = resolve_path(cam.get("detect"))
        if not detect_path.is_file():
            log.error("摄像头 %s 检测版素材缺失，跳过该路：%s", code, detect_path)
            continue
        cap = cv2.VideoCapture(str(detect_path))
        if not cap.isOpened():
            log.error("摄像头 %s 视频无法打开，跳过该路：%s", code, detect_path)
            cap.release()
            continue
        fps = float(cam.get("fps") or 5)
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        captures[code] = {"cap": cap, "fps": fps, "frame_count": frame_count, "index": 0, "detect": detect_path}
    return captures


def run_once(runtime: VisionRuntime) -> int:
    """处理一遍所有启用摄像头素材后退出：用统一虚拟时间轴让事件时间落在最近窗口。"""
    captures = open_captures(runtime.config)
    if not captures:
        log.error("没有可处理的摄像头素材")
        return 1
    dt = 1.0 / min(ctx["fps"] for ctx in captures.values())
    max_frames = max(ctx["frame_count"] for ctx in captures.values())
    if max_frames <= 0:
        log.error("摄像头素材帧数为 0，无法处理")
        for ctx in captures.values():
            ctx["cap"].release()
        return 1
    run_start = datetime.now().astimezone()
    base_dt = run_start - timedelta(seconds=max_frames * dt)
    log.info("开始 --once：%s 路素材，最长 %s 帧（%.1fs 虚拟时间轴）", len(captures), max_frames, max_frames * dt)
    # 每路读帧前上报一次心跳；失败不影响本轮推理
    for code in captures:
        runtime.reporter.heartbeat(code)

    for i in range(max_frames):
        t = round(i * dt, 6)
        now_dt = base_dt + timedelta(seconds=t)
        items: list[tuple[str, Any]] = []
        video_times: dict[str, float] = {}
        for code, ctx in captures.items():
            if i >= ctx["frame_count"] and ctx["frame_count"] > 0:
                continue
            ok, frame = ctx["cap"].read()
            if not ok:
                continue
            ctx["index"] = i
            items.append((code, frame))
            video_times[code] = t
        if items:
            runtime.process_tick(items, t, now_dt, video_times)

    # 文件末尾：关闭仍活跃的事件（正常尾部失焦已提前关闭）
    for code, ctx in captures.items():
        last_t = max(0.0, round(((ctx["index"] or 0)) * dt, 6))
        now_dt = base_dt + timedelta(seconds=last_t)
        evs = runtime.engine.finish_camera(code, last_t, now_dt, last_t)
        runtime.handle_events(evs, code)
        ctx["cap"].release()
    # 应用层关闭后尝试清空队列最多 5 秒
    runtime.reporter.flush(deadline_ts=time.time() + 5.0)
    if runtime.reporter.pending:
        log.warning("--once 结束时仍有 %s 条载荷未上报", len(runtime.reporter.pending))
    log.info("--once 完成：共发送 %s 条、剩余 %s 条", runtime.reporter.total_sent, len(runtime.reporter.pending))
    return 0


def run_loop(runtime: VisionRuntime) -> int:
    """常驻模式：按各摄像头 5fps 节拍循环播放素材，Ctrl+C 停止并收尾。"""
    captures = open_captures(runtime.config)
    if not captures:
        log.error("没有可处理的摄像头素材")
        return 1
    dt = 1.0 / min(ctx["fps"] for ctx in captures.values())
    start_wall = datetime.now().astimezone()
    start_mono = time.monotonic()
    log.info("进入常驻循环：%s 路素材，%.1f fps 节拍；Ctrl+C 停止", len(captures), 1.0 / dt)
    tick = 0
    t = 0.0
    now_dt = start_wall
    last_heartbeat = time.monotonic() - runtime.heartbeat_interval_sec
    try:
        while True:
            if time.monotonic() - last_heartbeat >= runtime.heartbeat_interval_sec:
                runtime.heartbeat_all()
                last_heartbeat = time.monotonic()
            tick_start = start_mono + tick * dt
            sleep_for = tick_start - time.monotonic()
            if sleep_for > 0:
                time.sleep(sleep_for)
            t = time.monotonic() - start_mono
            now_dt = datetime.now().astimezone()
            items: list[tuple[str, Any]] = []
            video_times: dict[str, float] = {}
            for code, ctx in captures.items():
                if ctx["frame_count"] > 0 and ctx["index"] >= ctx["frame_count"]:
                    # 文件播完回到开头：先关闭该路仍活跃的事件并重置候选/跟踪
                    last_video = max(0.0, ctx["frame_count"] * dt)
                    evs = runtime.engine.reset_camera(code, t, now_dt, last_video)
                    runtime.handle_events(evs, code)
                    ctx["index"] = 0
                    ctx["cap"].set(cv2.CAP_PROP_POS_FRAMES, 0)
                ok, frame = ctx["cap"].read()
                if not ok:
                    ctx["cap"].set(cv2.CAP_PROP_POS_FRAMES, 0)
                    continue
                items.append((code, frame))
                video_times[code] = ctx["index"] * dt
                ctx["index"] += 1
            if items:
                runtime.process_tick(items, t, now_dt, video_times)
            tick += 1
    except KeyboardInterrupt:
        log.info("收到 Ctrl+C，停止读帧并收尾…")
    finally:
        t = time.monotonic() - start_mono
        now_dt = datetime.now().astimezone()
        for code, ctx in captures.items():
            last_video = max(0.0, ctx["index"] * dt)
            evs = runtime.engine.finish_camera(code, t, now_dt, last_video)
            runtime.handle_events(evs, code)
            ctx["cap"].release()
        runtime.reporter.flush(deadline_ts=time.time() + 5.0)
        if runtime.reporter.pending:
            log.warning("退出时仍有 %s 条载荷未上报", len(runtime.reporter.pending))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="CampusGuard 算法检测服务")
    parser.add_argument("--config", default=str(SCRIPT_DIR / "config.yaml"), help="配置文件路径（默认 vision/config.yaml）")
    parser.add_argument("--once", action="store_true", help="处理一遍启用的素材后退出（验收用）")
    parser.add_argument("--no-sync-config", action="store_true", help="不从业务服务拉取配置，直接用本地 YAML")
    parser.add_argument(
        "--heartbeat-interval-sec", type=float, default=30.0,
        help="常驻模式心跳上报间隔（秒，默认 30）",
    )
    args = parser.parse_args()

    config = load_config(Path(args.config))
    runtime = VisionRuntime(config)
    runtime.reporter.wait_health()
    if not args.no_sync_config and sync_config(Path(args.config), runtime.reporter, config):
        # 配置已更新：重新校验并按新模型/规则构造运行时
        config = load_config(Path(args.config))
        runtime = VisionRuntime(config)
    runtime.heartbeat_interval_sec = max(1.0, args.heartbeat_interval_sec)
    if args.once:
        return run_once(runtime)
    return run_loop(runtime)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
