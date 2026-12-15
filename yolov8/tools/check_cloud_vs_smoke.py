# 诊断：cloud 是否在抢 smoke 的预测（cloud 作为"难负样本"的实际作用）
# 用法：python tools/check_cloud_vs_smoke.py
import numpy as np
from pathlib import Path
from collections import Counter
from ultralytics import YOLO

ROOT = Path(__file__).resolve().parent.parent
D = Path(r"F:\校园巡检系统\dataset\campus_safety_5cls_yolo")
NAMES = ["cloud", "fall", "fire", "flame", "smoke"]


def iou(a, b):
    """a, b: x1 y1 x2 y2"""
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


def load_gt(lp: Path, w, h):
    out = []
    if not lp.exists():
        return out
    for ln in lp.read_text(encoding="utf-8", errors="ignore").splitlines():
        q = ln.split()
        if len(q) != 5:
            continue
        c, xc, yc, bw, bh = int(float(q[0])), *[float(v) for v in q[1:]]
        out.append((c, ((xc - bw / 2) * w, (yc - bh / 2) * h, (xc + bw / 2) * w, (yc + bh / 2) * h)))
    return out


def main():
    model = YOLO(str(ROOT / "runs" / "campus_safety_5cls-2" / "weights" / "best.pt"))
    imgs_dir = D / "images" / "test"
    lbl_dir = D / "labels" / "test"

    # 只看真正含 smoke 或 cloud 的 test 图
    targets = []
    for lp in lbl_dir.glob("*.txt"):
        cls = {int(l.split()[0]) for l in lp.read_text(encoding="utf-8", errors="ignore").splitlines() if l.strip()}
        if cls & {0, 4}:
            stem = lp.stem
            for ext in (".jpg", ".jpeg", ".png"):
                p = imgs_dir / (stem + ext)
                if p.exists():
                    targets.append(p)
                    break
    print(f"含 cloud 或 smoke 的 test 图：{len(targets)} 张")

    res = model.predict([str(p) for p in targets], imgsz=800, conf=0.25, verbose=False)
    steal = {4: Counter(), 0: Counter()}   # 真值类别 -> 被谁匹配走
    for r in res:
        h, w = r.orig_shape
        gts = load_gt(lbl_dir / (Path(r.path).stem + ".txt"), w, h)
        preds = [(int(c), tuple(map(float, b))) for c, b in
                 zip(r.boxes.cls.tolist(), r.boxes.xyxy.tolist())] if r.boxes is not None else []
        for gc, gb in gts:
            if gc not in (0, 4):
                continue
            best_iou, best_cls = 0.0, None
            for pc, pb in preds:
                v = iou(gb, pb)
                if v > best_iou:
                    best_iou, best_cls = v, pc
            if best_iou >= 0.3:
                steal[gc][NAMES[best_cls]] += 1
            else:
                steal[gc]["未检出"] += 1

    for gc, name in ((4, "smoke"), (0, "cloud")):
        tot = sum(steal[gc].values())
        print(f"\n=== 真值 {name}（{tot} 个框，IoU≥0.3 匹配）===")
        for k, v in steal[gc].most_common():
            print(f"  {k:<8} {v:>4}  {v / max(tot, 1) * 100:5.1f}%")


if __name__ == "__main__":
    main()
