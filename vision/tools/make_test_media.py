"""方案 C：用数据集静态图合成测试视频（原始版 720p/25fps + 检测版 480p/5fps）。

不拍真实素材时，用「静态图 + 轻微平移/缩放」按规则时长合成 6 路摄像头的基础测试片段，
用于后续验证检测规则（连续帧确认、最短持续、去重、冷却、区域判定）；不是真实校园监控。
每段结构：lead（失焦无目标，2s）→ hold（目标持续出现）→ tail（失焦无目标，2~4s），
便于验证 open / update / close 三种推送状态。区域按 detection_region 种子多边形校验。

运行（在仓库根目录，使用算法环境）：
    D:\\software\\Anaconda3\\envs\\torch241_cu124\\python.exe vision\\tools\\make_test_media.py

输出：media/cam01.mp4..cam06.mp4（原始版）与 media/cam01_detect.mp4..cam06_detect.mp4（检测版），
另写 media/test_media_manifest.json 记录素材来源、时长与验收结果。media/ 已被 .gitignore 忽略。
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import cv2
import imageio_ffmpeg
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "yolov8"))  # 直接用本仓库的 ultralytics 源码（需在 import ultralytics 之前）
from ultralytics import YOLO  # noqa: E402

DATASET = Path("F:/校园巡检系统/dataset/campus_safety_5cls_yolo/images/train")
ASSETS = ROOT / "yolov8/ultralytics/assets"
MEDIA_DIR = ROOT / "media"

DET_W, DET_H, DET_FPS = 854, 480, 5
ORIG_W, ORIG_H, ORIG_FPS = 1280, 720, 25
BLUR_SIGMA = 35  # 失焦段：实测双模型在此模糊度下无 ≥0.25 的检出

# 检测区域种子数据（与 docs/schema.sql 的 detection_region 一致，坐标为归一化多边形）
REGIONS = {
    "cam02": {"name": "实验室核心操作区", "buffer": 8, "points": [[0.38, 0.30], [0.72, 0.28], [0.78, 0.76], [0.34, 0.78]]},
    "cam05": {"name": "消防通道 A 段禁停区", "buffer": 10, "points": [[0.10, 0.55], [0.92, 0.52], [0.94, 0.88], [0.08, 0.90]]},
    "cam06": {"name": "校门东侧禁停区", "buffer": 10, "points": [[0.18, 0.48], [0.86, 0.46], [0.90, 0.82], [0.14, 0.84]]},
}

# 每路摄像头一个主测事件；hold 秒数 >= 规则最短持续 + 余量（违停 180s / 消防通道 120s）
CLIPS = [
    {
        "cam": "cam01", "camera": "CAM-01 教学楼 3F 走廊东", "event": "fire", "label": "明火",
        "source": DATASET / "005294.jpg", "model": "special", "targets": ["fire", "flame"],
        "threshold": 0.35, "fit": (480, 480), "offset": (0, 0),
        "pan": 8, "pan_period": 8, "zoom": 0.025, "lead": 2, "hold": 5, "tail": 2,
        "note": "厨房灶台火焰图（fire 置信度约 0.80）",
    },
    {
        "cam": "cam02", "camera": "CAM-02 实验楼 B204 化学实验室", "event": "intrusion", "label": "禁区入侵",
        "source": ASSETS / "zidane.jpg", "crop": (700, 0, 1280, 720), "model": "general", "targets": ["person"],
        "threshold": 0.45, "fit": (560, 300), "offset": (0, -45),
        "pan": 8, "pan_period": 8, "zoom": 0.02, "lead": 2, "hold": 5, "tail": 2,
        "region": "cam02", "note": "zidane.jpg 裁出右侧单人，人物底边中心落在实验室核心操作区内",
    },
    {
        "cam": "cam03", "camera": "CAM-03 学生宿舍 7 号楼 2F 楼道", "event": "fall", "label": "跌倒",
        "source": DATASET / "001121.jpg", "model": "special", "targets": ["fall"],
        "threshold": 0.45, "fit": (480, 480), "offset": (0, 0),
        "pan": 8, "pan_period": 8, "zoom": 0.025, "lead": 2, "hold": 4, "tail": 2,
        "note": "人员倒地姿态（fall 置信度约 0.86）",
    },
    {
        "cam": "cam04", "camera": "CAM-04 图书馆 1F 大厅", "event": "smoke", "label": "烟雾",
        "source": DATASET / "005934.jpg", "model": "special", "targets": ["smoke"],
        "threshold": 0.40, "fit": (480, 480), "offset": (0, 0),
        "pan": 8, "pan_period": 8, "zoom": 0.025, "lead": 2, "hold": 5, "tail": 2,
        "note": "车辆冒出浓烟图（smoke 置信度约 0.72）",
    },
    {
        "cam": "cam05", "camera": "CAM-05 地下车库 消防通道 A 段", "event": "fire_lane", "label": "消防通道占用",
        "source": ASSETS / "bus.jpg", "model": "general", "targets": ["car", "truck", "bus"],
        "threshold": 0.50, "fit": (360, 480), "offset": (0, 0),
        "pan": 2, "pan_period": 60, "zoom": 0.004, "lead": 2, "hold": 126, "tail": 4,
        "region": "cam05", "stationary_px": 10, "note": "公交车静止在消防通道禁停区内，持续 126s（规则要求 120s）",
    },
    {
        "cam": "cam06", "camera": "CAM-06 校门东侧 单行通道", "event": "illegal_park", "label": "违停",
        "source": ASSETS / "bus.jpg", "model": "general", "targets": ["car", "truck", "bus"],
        "threshold": 0.50, "fit": (360, 480), "offset": (0, 0),
        "pan": 2, "pan_period": 60, "zoom": 0.004, "lead": 2, "hold": 186, "tail": 4,
        "region": "cam06", "stationary_px": 15, "note": "公交车静止在校门东侧禁停区内，持续 186s（规则要求 180s）",
    },
]


def build_base(source: np.ndarray, fit: tuple[int, int], offset: tuple[int, int]) -> np.ndarray:
    """把静态图放入 854x480 画布：背景为同图放大虚化，前景按 fit 框等比缩放居中后应用像素偏移。"""
    h, w = source.shape[:2]
    scale = max(DET_W / w, DET_H / h)
    bg_big = cv2.resize(source, (int(math.ceil(w * scale)), int(math.ceil(h * scale))), interpolation=cv2.INTER_LINEAR)
    bh, bw = bg_big.shape[:2]
    y0, x0 = (bh - DET_H) // 2, (bw - DET_W) // 2
    base = cv2.GaussianBlur(bg_big[y0:y0 + DET_H, x0:x0 + DET_W], (0, 0), 25)

    fit_w, fit_h = fit
    fg_scale = min(fit_w / w, fit_h / h)
    nw, nh = max(1, int(round(w * fg_scale))), max(1, int(round(h * fg_scale)))
    fg = cv2.resize(source, (nw, nh), interpolation=cv2.INTER_AREA if fg_scale < 1 else cv2.INTER_LINEAR)
    px = (DET_W - nw) // 2 + offset[0]
    py = (DET_H - nh) // 2 + offset[1]
    base[py:py + nh, px:px + nw] = fg
    return base


def render_frame(base: np.ndarray, clip: dict, sec: float) -> np.ndarray:
    """轻微平移 + 缓慢放大（模拟固定机位画面抖动），返回 854x480 BGR 帧。"""
    progress = min(max(sec / clip["hold"], 0.0), 1.0)
    z = 1.0 + clip["zoom"] * progress
    dx = clip["pan"] * math.sin(2 * math.pi * sec / clip["pan_period"])
    dy = 0.4 * clip["pan"] * math.cos(2 * math.pi * sec / clip["pan_period"])
    cx, cy = DET_W / 2.0, DET_H / 2.0
    matrix = np.float32([[z, 0, (1 - z) * cx + dx], [0, z, (1 - z) * cy + dy]])
    return cv2.warpAffine(base, matrix, (DET_W, DET_H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def encode_detect(frames_iter, out_path: Path, total_frames: int) -> None:
    """逐帧通过管道喂给 ffmpeg，H.264 / yuv420p，Chrome 可直接播放。"""
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "bgr24",
        "-s", f"{DET_W}x{DET_H}", "-r", str(DET_FPS), "-i", "-",
        "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out_path),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    count = 0
    try:
        for frame in frames_iter:
            proc.stdin.write(frame.tobytes())
            count += 1
    finally:
        proc.stdin.close()
        code = proc.wait()
    if code != 0 or count != total_frames:
        raise RuntimeError(f"ffmpeg 检测版编码失败 {out_path} code={code} frames={count}/{total_frames}")


def make_original(detect_path: Path, orig_path: Path) -> None:
    """从检测版上采样生成原始版（720p/25fps）：方案 C 无更高清源，仅用于播放/截片段联调。"""
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(detect_path),
        "-vf", f"scale={ORIG_W}:{ORIG_H}:flags=lanczos,fps={ORIG_FPS}", "-an",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(orig_path),
    ]
    subprocess.run(cmd, check=True)


def detect(model: YOLO, frame: np.ndarray) -> list[tuple[str, float, list[float]]]:
    """返回 [(类别名, 置信度, [x1,y1,x2,y2])...]（仅 conf>=0.25）。"""
    res = model.predict(frame, imgsz=480, conf=0.25, verbose=False)[0]
    return [
        (model.names[int(box.cls)], float(box.conf), [float(v) for v in box.xyxy[0]])
        for box in res.boxes
    ]


def target_boxes(dets, targets):
    return [(name, conf, box) for name, conf, box in dets if name in targets]


def inside_region(cam: str, box: list[float]) -> tuple[bool, float]:
    """按规则口径用检测框底边中心点判断：点在内缩 buffer_px 的多边形内才算进入。"""
    region = REGIONS[cam]
    poly = np.array([[p[0] * DET_W, p[1] * DET_H] for p in region["points"]], dtype=np.float32)
    x = (box[0] + box[2]) / 2.0
    y = box[3]
    distance = cv2.pointPolygonTest(poly, (float(x), float(y)), True)
    return distance >= region["buffer"], float(distance)


def verify_clip(clip: dict, samples: dict, models: dict) -> dict:
    """用双模型复核渲染样帧：lead/tail 无目标、hold 命中且过阈值，区域/静止条件成立。"""
    model = models[clip["model"]]
    targets = clip["targets"]
    report = {"samples": {}}

    for key in ("lead", "tail"):
        dets = target_boxes(detect(model, samples[key]), targets)
        best = max((c for _, c, _ in dets), default=0.0)
        report["samples"][key] = {"maxConf": round(best, 3), "noTarget": best < 0.25}
    mid_dets = target_boxes(detect(model, samples["mid"]), targets)
    mid_best = max(mid_dets, key=lambda item: item[1]) if mid_dets else None
    report["samples"]["mid"] = {
        "maxConf": round(mid_best[1], 3) if mid_best else 0.0,
        "class": mid_best[0] if mid_best else None,
        "box": [round(v, 1) for v in mid_best[2]] if mid_best else None,
    }
    ok = (
        report["samples"]["lead"]["noTarget"]
        and report["samples"]["tail"]["noTarget"]
        and mid_best is not None
        and mid_best[1] >= clip["threshold"]
    )
    if clip.get("region"):
        inside, distance = inside_region(clip["cam"], mid_best[2]) if mid_best else (False, -999.0)
        report["region"] = {
            "name": REGIONS[clip["cam"]]["name"], "bufferPx": REGIONS[clip["cam"]]["buffer"],
            "inside": bool(inside), "edgeDistancePx": round(distance, 1),
        }
        ok = ok and inside
    if clip.get("stationary_px"):
        box_a = samples["stationaryA"]
        box_b = samples["stationaryB"]
        da = target_boxes(detect(model, box_a), targets)
        db = target_boxes(detect(model, box_b), targets)
        best_a = max(da, key=lambda item: item[1]) if da else None
        best_b = max(db, key=lambda item: item[1]) if db else None
        if best_a and best_b:
            pa = ((best_a[2][0] + best_a[2][2]) / 2.0, best_a[2][3])
            pb = ((best_b[2][0] + best_b[2][2]) / 2.0, best_b[2][3])
            displacement = math.hypot(pb[0] - pa[0], pb[1] - pa[1])
            report["stationary"] = {
                "displacementPx": round(displacement, 2),
                "thresholdPx": clip["stationary_px"],
                "ok": displacement < clip["stationary_px"],
            }
            ok = ok and displacement < clip["stationary_px"]
        else:
            report["stationary"] = {"displacementPx": None, "thresholdPx": clip["stationary_px"], "ok": False}
            ok = False
    report["ok"] = bool(ok)
    return report


def file_meta(path: Path) -> dict:
    cap = cv2.VideoCapture(str(path))
    meta = {
        "width": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
        "height": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
        "fps": round(cap.get(cv2.CAP_PROP_FPS), 2),
        "frames": int(cap.get(cv2.CAP_PROP_FRAME_COUNT)),
        "sizeMB": round(path.stat().st_size / 1024 / 1024, 2),
    }
    cap.release()
    return meta


def main() -> int:
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    models = {
        "special": YOLO(str(ROOT / "yolov8/runs/campus_safety_5cls/weights/best.pt")),
        "general": YOLO(str(ROOT / "yolov8/yolov8s.pt")),
    }
    manifest = {"detect": {"width": DET_W, "height": DET_H, "fps": DET_FPS},
                "original": {"width": ORIG_W, "height": ORIG_H, "fps": ORIG_FPS}, "clips": []}
    all_ok = True
    for clip in CLIPS:
        source = cv2.imread(str(clip["source"]))
        if source is None:
            raise SystemExit(f"素材图缺失：{clip['source']}")
        if clip.get("crop"):
            cx1, cy1, cx2, cy2 = clip["crop"]
            source = source[cy1:cy2, cx1:cx2]
        base = build_base(source, clip["fit"], clip["offset"])
        lead_f, hold_f, tail_f = (clip["lead"] * DET_FPS, clip["hold"] * DET_FPS, clip["tail"] * DET_FPS)
        total = lead_f + hold_f + tail_f
        neutral_base = cv2.GaussianBlur(base, (0, 0), BLUR_SIGMA)
        sample_indices = {
            lead_f // 2: "lead",
            lead_f + hold_f // 2: "mid",
            lead_f + hold_f + tail_f // 2: "tail",
        }
        if clip.get("stationary_px"):
            # 静止判定看 5 帧（1 秒）内位移；取稳帧后相邻 1 秒的两帧对比
            sample_indices[lead_f + DET_FPS * 2] = "stationaryA"
            sample_indices[lead_f + DET_FPS * 3] = "stationaryB"
        samples = {}

        def frames():
            for i in range(total):
                if lead_f <= i < lead_f + hold_f:
                    sec = (i - lead_f) / DET_FPS
                    frame = render_frame(base, clip, sec)
                else:
                    frame = neutral_base
                if i in sample_indices:
                    samples[sample_indices[i]] = frame.copy()
                yield frame

        detect_path = MEDIA_DIR / f"{clip['cam']}_detect.mp4"
        orig_path = MEDIA_DIR / f"{clip['cam']}.mp4"
        encode_detect(frames(), detect_path, total)
        make_original(detect_path, orig_path)
        check = verify_clip(clip, samples, models)
        all_ok = all_ok and check["ok"]
        entry = {
            "cam": clip["cam"],
            "camera": clip["camera"],
            "event": clip["event"],
            "label": clip["label"],
            "source": str(clip["source"]).replace("\\", "/"),
            "note": clip["note"],
            "leadSec": clip["lead"],
            "holdSec": clip["hold"],
            "tailSec": clip["tail"],
            "durationSec": total / DET_FPS,
            "detectFile": str(detect_path.relative_to(ROOT)).replace("\\", "/"),
            "originalFile": str(orig_path.relative_to(ROOT)).replace("\\", "/"),
            "detectMeta": file_meta(detect_path),
            "originalMeta": file_meta(orig_path),
            "verify": check,
        }
        manifest["clips"].append(entry)
        print(f"[{'OK' if check['ok'] else 'FAIL'}] {clip['cam']} {clip['label']} "
              f"{entry['durationSec']:.0f}s detect={entry['detectMeta']['width']}x{entry['detectMeta']['height']}@{entry['detectMeta']['fps']}fps "
              f"orig={entry['originalMeta']['width']}x{entry['originalMeta']['height']}@{entry['originalMeta']['fps']}fps "
              f"midConf={check['samples']['mid']['maxConf']} "
              f"lead={check['samples']['lead']['maxConf']} tail={check['samples']['tail']['maxConf']}"
              + (f" region={check['region']['inside']} d={check['region']['edgeDistancePx']}" if "region" in check else "")
              + (f" static={check['stationary']['displacementPx']}px" if "stationary" in check else ""))
    manifest_path = MEDIA_DIR / "test_media_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"manifest -> {manifest_path}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
