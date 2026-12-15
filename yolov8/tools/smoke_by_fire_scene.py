# 诊断：smoke 检出率在「纯烟图」与「有火图」上的差异
# 结论用于判断这版权重能用在什么场景
from pathlib import Path
from collections import Counter

from ultralytics import YOLO

D = Path(r"F:\校园巡检系统\dataset\campus_safety_5cls_yolo")
MODEL = Path(__file__).resolve().parent.parent / "models" / "campus_safety_5cls_v2_best.pt"
CONF = 0.10          # 放宽阈值，只判断"有没有能力看到"
IOU_THR = 0.30


def iou(a, b):
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


def gt_boxes(lp, w, h):
    out = []
    for ln in lp.read_text(encoding="utf-8", errors="ignore").splitlines():
        q = ln.split()
        if len(q) != 5:
            continue
        c, xc, yc, bw, bh = int(float(q[0])), *[float(v) for v in q[1:]]
        out.append((c, ((xc - bw / 2) * w, (yc - bh / 2) * h, (xc + bw / 2) * w, (yc + bh / 2) * h)))
    return out


def main():
    model = YOLO(str(MODEL))
    lbl_dir = D / "labels" / "test"
    img_dir = D / "images" / "test"

    items = []
    for lp in lbl_dir.glob("*.txt"):
        gts = gt_boxes(lp, 1, 1)
        if not any(c == 4 for c, _ in gts):
            continue
        for ext in (".jpg", ".jpeg", ".png"):
            p = img_dir / (lp.stem + ext)
            if p.exists():
                items.append((p, lp))
                break
    print(f"含 smoke 真值的 test 图：{len(items)} 张")

    res = model.predict([str(p) for p, _ in items], imgsz=800, conf=CONF, verbose=False)

    stat = {True: Counter(), False: Counter()}   # 有火 / 无火
    for (p, lp), r in zip(items, res):
        h, w = r.orig_shape
        gts = gt_boxes(lp, w, h)
        has_fire = any(c in (2, 3) for c, _ in gts)
        preds = [(int(c), tuple(map(float, b))) for c, b in
                 zip(r.boxes.cls.tolist(), r.boxes.xyxy.tolist())] if r.boxes is not None else []
        for gc, gb in gts:
            if gc != 4:
                continue
            best = max((iou(gb, pb) for pc, pb in preds if pc == 4), default=0.0)
            stat[has_fire]["框总数"] += 1
            if best >= IOU_THR:
                stat[has_fire]["命中"] += 1
        stat[has_fire]["图数"] += 1

    for key, label in ((True, "有火/火焰的图（山火、火场）"), (False, "纯烟图（烟囱、无明火）")):
        s = stat[key]
        n, hit = s["框总数"], s["命中"]
        print(f"{label:<26} 图 {s['图数']:>3}  框 {n:>3}  命中 {hit:>3}  召回 {hit / max(n, 1):.2f}")


if __name__ == "__main__":
    main()
