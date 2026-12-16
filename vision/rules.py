"""CampusGuard 检测规则引擎（纯逻辑，不依赖模型与文件 IO）。

两套确认机制（docs/05 §4/§5）：
1. 连续帧类（fire/smoke/fall，confirm_frames > 0）：连续命中帧数 + 最短持续秒数，允许 max_gap_frames 帧中断；
   targetId 用 32px 网格四舍五入量化：B{regionId或0}-{qx}-{qy}。
2. 跟踪类（intrusion/illegal_park/fire_lane，confirm_frames == 0）：通用模型检测做 IoU 贪心跟踪（TRK-0001...），
   底边中心点 + 内缩/外扩 buffer 迟滞判定区域；intrusion 只看停留时长，车辆规则还要求最近 N 帧底边中心
   最大位移 < stationary_threshold_px（静止）。

去重键 eventKey = cameraCode|ruleId|eventType|targetId；同一 key 活跃期只开一个事件；关闭后进入 cooldown_sec。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Any

import cv2
import numpy as np

FRAME_W, FRAME_H = 854, 480
EPS = 1e-9
TRACK_MAX_MISSES = 30
LEVEL_ORDER = ["low", "mid", "high"]


@dataclass
class Detection:
    """单帧单模型的检测框（xyxy，480p 像素坐标）。"""

    cls_name: str
    conf: float
    bbox: tuple[float, float, float, float]

    @property
    def center(self) -> tuple[float, float]:
        x1, y1, x2, y2 = self.bbox
        return (x1 + x2) / 2.0, (y1 + y2) / 2.0

    @property
    def bottom_center(self) -> tuple[float, float]:
        x1, _y1, x2, y2 = self.bbox
        return (x1 + x2) / 2.0, float(y2)


@dataclass
class RuleEvent:
    """规则引擎输出的一次上报状态（open/update/close），由 infer.py 负责生成媒体并转成 HTTP 载荷。"""

    state: str
    camera_code: str
    rule_id: int
    event_key: str
    event_type: str
    event_level: str
    target_id: str
    start_dt: datetime
    end_dt: datetime | None
    duration_sec: int
    confidence: float | None
    bbox: tuple[float, float, float, float] | None
    video_start_sec: float
    video_end_sec: float | None = None
    snapshot_path: str | None = None
    clip_path: str | None = None


@dataclass
class _ActiveEvent:
    camera_code: str
    rule_id: int
    event_key: str
    target_id: str
    event_type: str
    start_t: float
    start_dt: datetime
    video_start_sec: float
    last_t: float
    last_sent_t: float
    conf: float | None
    bbox: tuple[float, float, float, float] | None
    level: str
    kind: str  # "presence" or "tracking"


@dataclass
class _PresenceCandidate:
    frames: int = 0
    first_t: float = 0.0
    last_t: float = 0.0
    gap: int = 0
    conf: float = 0.0
    bbox: tuple[float, float, float, float] | None = None


@dataclass
class _Track:
    track_id: str
    cls_name: str
    bbox: tuple[float, float, float, float]
    conf: float
    last_seen: int = 0
    misses: int = 0

    @property
    def bottom_center(self) -> tuple[float, float]:
        x1, _y1, x2, y2 = self.bbox
        return (x1 + x2) / 2.0, float(y2)


@dataclass
class _TrackRuleState:
    in_region: bool
    enter_t: float
    enter_video_sec: float
    last_t: float
    gap: int
    positions: list[tuple[float, float]] = field(default_factory=list)
    conf: float = 0.0
    bbox: tuple[float, float, float, float] | None = None


def iou(box_a: tuple[float, float, float, float], box_b: tuple[float, float, float, float]) -> float:
    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    denom = area_a + area_b - inter
    return inter / denom if denom > 0 else 0.0


def max_pairwise_displacement(points: list[tuple[float, float]]) -> float:
    """最近 N 帧底边中心点的最大两点欧氏距离。"""
    if len(points) < 2:
        return 0.0
    best = 0.0
    for i in range(len(points)):
        for j in range(i + 1, len(points)):
            dx = points[i][0] - points[j][0]
            dy = points[i][1] - points[j][1]
            best = max(best, (dx * dx + dy * dy) ** 0.5)
    return best


def _parse_active_time(value: Any) -> time | None:
    if value is None or value == "":
        return None
    if isinstance(value, time):
        return value
    text = str(value).strip()
    parts = text.split(":")
    if len(parts) == 2:
        return time(int(parts[0]), int(parts[1]))
    if len(parts) == 3:
        return time(int(parts[0]), int(parts[1]), int(parts[2]))
    raise ValueError(f"非法时段：{value}")


def level_for(rule: dict, duration_sec: float) -> str:
    """默认等级取 level_rules.default；持续超过 2×min_duration_sec 升一级，最高 high，不降级。"""
    base = ((rule.get("levelRules") or {}).get("default") or "mid").strip().lower()
    if base not in LEVEL_ORDER:
        base = "mid"
    min_dur = float(rule.get("minDurationSec") or 0)
    idx = LEVEL_ORDER.index(base)
    if min_dur > 0 and duration_sec > 2.0 * min_dur:
        idx = min(idx + 1, len(LEVEL_ORDER) - 1)
    return LEVEL_ORDER[idx]


def event_key_for(camera_code: str, rule_id: int, event_type: str, target_id: str) -> str:
    return f"{camera_code}|{rule_id}|{event_type}|{target_id}"


def _floor_sec(seconds: float) -> int:
    """向下取整秒，加极小容差避免 3.0 计算成 2.999999。"""
    return max(0, int(seconds + 1e-6))


class RuleEngine:
    """多摄像头规则引擎：每次喂入一帧各模型检测结果，返回待上报的 RuleEvent 列表。"""

    def __init__(self, config: dict):
        self.cameras: dict[str, dict] = {c["code"]: c for c in config["cameras"]}
        self.regions: dict[int, dict] = {}
        for reg in config["regions"]:
            points = np.array([[p[0] * FRAME_W, p[1] * FRAME_H] for p in reg["points"]], dtype=np.float32)
            self.regions[int(reg["id"])] = {
                "id": int(reg["id"]),
                "cameraCode": reg.get("cameraCode"),
                "bufferPx": float(reg.get("bufferPx", 0)),
                "enabled": bool(reg.get("enabled", True)),
                "poly": points,
            }
        self.rules_by_camera: dict[str, list[dict]] = {}
        for rule in config["rules"]:
            if not rule.get("enabled", True):
                continue
            self.rules_by_camera.setdefault(rule["cameraCode"], []).append(rule)

        self._frame_ids: dict[str, int] = {}
        self._tracks: dict[str, list[_Track]] = {}
        self._track_seq: dict[str, int] = {}
        self._presence: dict[tuple[str, int], dict[str, _PresenceCandidate]] = {}
        self._track_rules: dict[tuple[str, int, str], _TrackRuleState] = {}
        self._active: dict[str, _ActiveEvent] = {}  # eventKey -> active
        self._active_by_rule_target: dict[tuple[str, int, str], str] = {}
        self._cooldown: dict[str, float] = {}

    # ---------- 公共辅助 ----------
    def _rule_active_now(self, rule: dict, now_dt: datetime) -> bool:
        start = _parse_active_time(rule.get("activeStart"))
        end = _parse_active_time(rule.get("activeEnd"))
        if start is None or end is None:
            return True
        current = now_dt.time()
        if start <= end:
            return start <= current <= end
        # 跨午夜时段
        return current >= start or current <= end

    def _in_cooldown(self, key: str, t: float) -> bool:
        expiry = self._cooldown.get(key)
        if expiry is None:
            return False
        if t >= expiry:
            del self._cooldown[key]
            return False
        return True

    def _emit(
        self,
        state: str,
        rule: dict,
        camera_code: str,
        target_id: str,
        start_t: float,
        last_t: float,
        now_t: float,
        now_dt: datetime,
        video_start_sec: float,
        video_end_sec: float | None,
        conf: float | None,
        bbox: tuple[float, float, float, float] | None,
        level: str,
    ) -> RuleEvent:
        key = event_key_for(camera_code, int(rule["id"]), rule["eventType"], target_id)
        start_dt = now_dt - timedelta(seconds=max(0.0, now_t - start_t))
        end_dt = None
        if state == "close":
            end_dt = now_dt - timedelta(seconds=max(0.0, now_t - last_t))
        duration = _floor_sec(max(0.0, last_t - start_t))
        return RuleEvent(
            state=state,
            camera_code=camera_code,
            rule_id=int(rule["id"]),
            event_key=key,
            event_type=rule["eventType"],
            event_level=level,
            target_id=target_id,
            start_dt=start_dt,
            end_dt=end_dt,
            duration_sec=duration,
            confidence=round(float(conf), 3) if conf is not None else None,
            bbox=bbox,
            video_start_sec=video_start_sec,
            video_end_sec=video_end_sec,
        )

    def _open_event(
        self,
        rule: dict,
        camera_code: str,
        target_id: str,
        start_t: float,
        last_t: float,
        now_t: float,
        now_dt: datetime,
        video_start_sec: float,
        video_end_sec: float | None,
        conf: float,
        bbox: tuple[float, float, float, float],
        kind: str,
    ) -> RuleEvent:
        duration = max(0.0, last_t - start_t)
        level = level_for(rule, duration)
        key = event_key_for(camera_code, int(rule["id"]), rule["eventType"], target_id)
        start_dt = now_dt - timedelta(seconds=max(0.0, now_t - start_t))
        active = _ActiveEvent(
            camera_code=camera_code,
            rule_id=int(rule["id"]),
            event_key=key,
            target_id=target_id,
            event_type=rule["eventType"],
            start_t=start_t,
            start_dt=start_dt,
            video_start_sec=video_start_sec,
            last_t=last_t,
            last_sent_t=last_t,
            conf=conf,
            bbox=bbox,
            level=level,
            kind=kind,
        )
        self._active[key] = active
        self._active_by_rule_target[(camera_code, int(rule["id"]), target_id)] = key
        return self._emit("open", rule, camera_code, target_id, start_t, last_t, now_t, now_dt, video_start_sec, video_end_sec, conf, bbox, level)

    def _update_event(
        self,
        rule: dict,
        active: _ActiveEvent,
        now_t: float,
        now_dt: datetime,
        video_end_sec: float | None,
        conf: float,
        bbox: tuple[float, float, float, float],
    ) -> RuleEvent | None:
        # 每次命中都刷新最后命中时间/置信度/框，保证 close 时段的时长与置信度准确
        active.last_t = now_t
        active.conf = conf
        active.bbox = bbox
        if now_t - active.last_sent_t < 1.0 - 1e-9:
            return None
        active.last_sent_t = now_t
        level = level_for(rule, now_t - active.start_t)
        active.level = level
        return self._emit("update", rule, active.camera_code, active.target_id, active.start_t, now_t, now_t, now_dt, active.video_start_sec, video_end_sec, conf, bbox, level)

    def _close_event(self, rule: dict, active: _ActiveEvent, now_t: float, now_dt: datetime, video_end_sec: float | None) -> RuleEvent:
        self._active.pop(active.event_key, None)
        self._active_by_rule_target.pop((active.camera_code, active.rule_id, active.target_id), None)
        self._cooldown[active.event_key] = now_t + float(rule.get("cooldownSec") or 0)
        level = level_for(rule, active.last_t - active.start_t)
        return self._emit(
            "close", rule, active.camera_code, active.target_id, active.start_t, active.last_t,
            now_t, now_dt, active.video_start_sec, video_end_sec, active.conf, active.bbox, level,
        )

    # ---------- 连续帧类规则 ----------
    def _process_presence(self, camera_code: str, rule: dict, detections: list[Detection], t: float, now_dt: datetime, video_time: float) -> list[RuleEvent]:
        out: list[RuleEvent] = []
        if not self._rule_active_now(rule, now_dt):
            return out
        rkey = (camera_code, int(rule["id"]))
        candidates = self._presence.setdefault(rkey, {})
        allowed = set(rule.get("classNames") or [])
        threshold = float(rule.get("confThreshold") or 0.4)

        best: Detection | None = None
        for det in detections:
            if det.cls_name in allowed and det.conf >= threshold:
                if best is None or det.conf > best.conf:
                    best = det

        hit_tid: str | None = None
        if best is not None:
            cx, cy = best.center
            qx = int(round(cx / 32.0))
            qy = int(round(cy / 32.0))
            region_or_zero = int(rule.get("regionId") or 0)
            hit_tid = f"B{region_or_zero}-{qx}-{qy}"
            cand = candidates.get(hit_tid)
            if cand is None:
                cand = _PresenceCandidate(frames=0, first_t=t, last_t=t, gap=0)
                candidates[hit_tid] = cand
            cand.frames += 1
            cand.last_t = t
            cand.gap = 0
            cand.conf = best.conf
            cand.bbox = best.bbox
            key = event_key_for(camera_code, int(rule["id"]), rule["eventType"], hit_tid)
            active = self._active.get(key)
            if active is not None:
                upd = self._update_event(rule, active, t, now_dt, video_time, best.conf, best.bbox)
                if upd:
                    out.append(upd)
            else:
                need_frames = int(rule.get("confirmFrames") or 1)
                min_dur = float(rule.get("minDurationSec") or 0)
                if (
                    cand.frames >= need_frames
                    and (t - cand.first_t) >= min_dur - EPS
                    and not self._in_cooldown(key, t)
                ):
                    out.append(
                        self._open_event(
                            rule, camera_code, hit_tid, cand.first_t, t, t, now_dt,
                            max(0.0, video_time - (t - cand.first_t)), video_time,
                            best.conf, best.bbox, "presence",
                        )
                    )

        max_gap = int(rule.get("maxGapFrames") or 0)
        for tid in list(candidates.keys()):
            if tid == hit_tid:
                continue
            cand = candidates[tid]
            cand.gap += 1
            key = event_key_for(camera_code, int(rule["id"]), rule["eventType"], tid)
            if cand.gap > max_gap:
                active = self._active.get(key)
                if active is not None:
                    out.append(self._close_event(rule, active, t, now_dt, video_time))
                candidates.pop(tid, None)
        return out

    # ---------- 跟踪类规则 ----------
    def _update_tracks(self, camera_code: str, general_dets: list[Detection], frame_id: int) -> list[_Track]:
        tracks = self._tracks.setdefault(camera_code, [])
        # 贪心 IoU 匹配（同类别、IoU >= 0.3）
        pairs: list[tuple[float, int, int]] = []
        for ti, track in enumerate(tracks):
            for di, det in enumerate(general_dets):
                if det.cls_name != track.cls_name:
                    continue
                score = iou(track.bbox, det.bbox)
                if score >= 0.3:
                    pairs.append((score, ti, di))
        pairs.sort(key=lambda item: item[0], reverse=True)
        used_t: set[int] = set()
        used_d: set[int] = set()
        for _score, ti, di in pairs:
            if ti in used_t or di in used_d:
                continue
            used_t.add(ti)
            used_d.add(di)
            track = tracks[ti]
            track.bbox = general_dets[di].bbox
            track.conf = general_dets[di].conf
            track.last_seen = frame_id
            track.misses = 0
        # 未匹配 track 计丢失；超过上限移除
        alive: list[_Track] = []
        for ti, track in enumerate(tracks):
            if ti not in used_t and track.last_seen != frame_id:
                track.misses += 1
            if track.misses <= TRACK_MAX_MISSES:
                alive.append(track)
        # 未匹配检测新建 track
        for di, det in enumerate(general_dets):
            if di in used_d:
                continue
            seq = self._track_seq.get(camera_code, 0) + 1
            self._track_seq[camera_code] = seq
            alive.append(
                _Track(
                    track_id=f"TRK-{seq:04d}",
                    cls_name=det.cls_name,
                    bbox=det.bbox,
                    conf=det.conf,
                    last_seen=frame_id,
                    misses=0,
                )
            )
        self._tracks[camera_code] = alive
        return alive

    def _region_hit_state(self, region: dict | None, point: tuple[float, float], was_inside: bool) -> str:
        """返回 enter / stay / exit / stay_out；buffer 迟滞：进入用内缩多边形，退出用外扩多边形。"""
        if region is None:
            return "stay" if was_inside else "enter"
        signed = float(cv2.pointPolygonTest(region["poly"], (float(point[0]), float(point[1])), True))
        buffer_px = region["bufferPx"]
        if not was_inside:
            return "enter" if signed >= buffer_px else "stay_out"
        return "exit" if signed < -buffer_px else "stay"

    def _process_tracking(
        self,
        camera_code: str,
        rule: dict,
        tracks: list[_Track],
        frame_id: int,
        t: float,
        now_dt: datetime,
        video_time: float,
    ) -> list[RuleEvent]:
        out: list[RuleEvent] = []
        if not self._rule_active_now(rule, now_dt):
            return out
        allowed = set(rule.get("classNames") or [])
        threshold = float(rule.get("confThreshold") or 0.5)
        max_gap = int(rule.get("maxGapFrames") or 0)
        min_dur = float(rule.get("minDurationSec") or 0)
        stationary_px = float(rule.get("stationaryThresholdPx") or 0)
        n_frames = int(rule.get("confirmFrames") or 5)
        if n_frames <= 0:
            n_frames = 5

        region = None
        if rule.get("regionId") is not None:
            region = self.regions.get(int(rule["regionId"]))
            if region is None or not region.get("enabled", True):
                return out  # 区域不存在/停用：无法判定，整条规则跳过

        current_track_ids: set[str] = set()
        for track in tracks:
            rkey3 = (camera_code, int(rule["id"]), track.track_id)
            entry = self._track_rules.get(rkey3)
            is_hit = (
                track.last_seen == frame_id
                and track.cls_name in allowed
                and track.conf >= threshold
            )
            if not is_hit:
                if entry is not None:
                    entry.gap += 1
                    if entry.gap > max_gap:
                        key = self._active_by_rule_target.get(rkey3)
                        if key and key in self._active:
                            out.append(self._close_event(rule, self._active[key], t, now_dt, video_time))
                        self._track_rules.pop(rkey3, None)
                continue

            current_track_ids.add(track.track_id)
            point = track.bottom_center
            if entry is None:
                hit_state = self._region_hit_state(region, point, False)
                if hit_state != "enter":
                    continue
                entry = _TrackRuleState(
                    in_region=True,
                    enter_t=t,
                    enter_video_sec=video_time,
                    last_t=t,
                    gap=0,
                    positions=[point],
                    conf=track.conf,
                    bbox=track.bbox,
                )
                self._track_rules[rkey3] = entry
            else:
                hit_state = self._region_hit_state(region, point, entry.in_region)
                if hit_state == "exit":
                    key = self._active_by_rule_target.get(rkey3)
                    if key and key in self._active:
                        out.append(self._close_event(rule, self._active[key], t, now_dt, video_time))
                    self._track_rules.pop(rkey3, None)
                    continue
                entry.last_t = t
                entry.gap = 0
                entry.conf = track.conf
                entry.bbox = track.bbox
                entry.positions.append(point)
                if len(entry.positions) > n_frames:
                    entry.positions = entry.positions[-n_frames:]

            # 静止判定
            static_ok = True
            if stationary_px > 0:
                static_ok = len(entry.positions) >= n_frames and max_pairwise_displacement(entry.positions) < stationary_px
            duration_now = t - entry.enter_t
            key = event_key_for(camera_code, int(rule["id"]), rule["eventType"], track.track_id)
            active = self._active.get(key)
            if active is not None:
                upd = self._update_event(rule, active, t, now_dt, video_time, track.conf, track.bbox)
                if upd:
                    out.append(upd)
            elif (
                duration_now >= min_dur - EPS
                and static_ok
                and not self._in_cooldown(key, t)
            ):
                out.append(
                    self._open_event(
                        rule, camera_code, track.track_id, entry.enter_t, t, t, now_dt,
                        entry.enter_video_sec, video_time, track.conf, track.bbox, "tracking",
                    )
                )
        return out

    # ---------- 对外 API ----------
    def process_frame(
        self,
        camera_code: str,
        t: float,
        now_dt: datetime,
        video_time: float,
        detections: dict[str, list[Detection]],
    ) -> list[RuleEvent]:
        """处理一路摄像头的一帧：detections 为 {"general": [...], "special": [...]}。"""
        if camera_code not in self.cameras:
            return []
        frame_id = self._frame_ids.get(camera_code, 0) + 1
        self._frame_ids[camera_code] = frame_id
        general_dets = detections.get("general", [])
        special_dets = detections.get("special", [])
        tracks = self._update_tracks(camera_code, general_dets, frame_id)

        out: list[RuleEvent] = []
        for rule in self.rules_by_camera.get(camera_code, []):
            if int(rule.get("confirmFrames") or 0) > 0:
                out.extend(self._process_presence(camera_code, rule, special_dets, t, now_dt, video_time))
            else:
                out.extend(self._process_tracking(camera_code, rule, tracks, frame_id, t, now_dt, video_time))
        # 任何规则都处理完毕后，清理已关闭事件对应的候选/状态
        self._cleanup_closed()
        return out

    def _cleanup_closed(self) -> None:
        """事件 key 已经不在 active 中时，同步移除其候选/跟踪状态由各自路径完成；此处只清理过期冷却。"""
        # 实际删除在到达冷却时间时由 _in_cooldown 惰性完成；保留此钩子便于扩展

    def finish_camera(self, camera_code: str, t: float, now_dt: datetime, video_time: float) -> list[RuleEvent]:
        """摄像头读到文件末尾或退出时：关闭该路所有活跃事件（endTime 用各自最后命中时间）。"""
        out: list[RuleEvent] = []
        for key in list(self._active.keys()):
            active = self._active[key]
            if active.camera_code != camera_code:
                continue
            rule = next((r for r in self.rules_by_camera.get(camera_code, []) if int(r["id"]) == active.rule_id), None)
            if rule is None:
                continue
            out.append(self._close_event(rule, active, t, now_dt, video_time))
        return out

    def reset_camera(self, camera_code: str, t: float, now_dt: datetime, video_time: float) -> list[RuleEvent]:
        """循环播放换圈或摄像头重连：关闭活跃事件并清空候选/跟踪状态（保留冷却与跟踪序号）。"""
        out = self.finish_camera(camera_code, t, now_dt, video_time)
        self._tracks[camera_code] = []
        self._frame_ids.pop(camera_code, None)
        for rkey in [k for k in self._presence.keys() if k[0] == camera_code]:
            self._presence.pop(rkey, None)
        for rkey3 in [k for k in self._track_rules.keys() if k[0] == camera_code]:
            self._track_rules.pop(rkey3, None)
        return out

    def close_all(self, t: float, now_dt: datetime) -> list[RuleEvent]:
        """关闭所有摄像头活跃事件（退出/EOF 兜底），video_end 用当前 video_time 未知时置 None。"""
        out: list[RuleEvent] = []
        for camera_code in list(self.cameras.keys()):
            out.extend(self.finish_camera(camera_code, t, now_dt, None))
        return out
