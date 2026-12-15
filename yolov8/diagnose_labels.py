# diagnose_labels.py
# 扫描 smoke 标注，按可疑程度排序，输出清单和缩略图拼板
# 用法：python diagnose_labels.py [--split train|val|train,val] [--top 24]
# VSCode 解释器：D:\software\Anaconda3\envs\torch241_cu124\python.exe

import argparse
import csv
from pathlib import Path

from PIL import Image, ImageDraw, ImageStat

ROOT = Path(r"F:\校园巡检系统\dataset\campus_safety_5cls_yolo")
OUT = Path(__file__).resolve().parent / "runs" / "diagnose_labels"
SMOKE, FIRE = 4, 2


def read_boxes(label_path: Path):
    boxes = {}
    if not label_path.exists():
        return boxes
    for line in label_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) != 5:
            continue
        c = int(parts[0])
        x, y, w, h = map(float, parts[1:])
        boxes.setdefault(c, []).append((x - w / 2, y - h / 2, x + w / 2, y + h / 2, c))
    return boxes


def iou(a, b):
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def suspicion(img_path: Path, boxes):
    """返回 (分数, 原因列表)，只对含 smoke 的图有意义"""
    sk = boxes.get(SMOKE, [])
    if not sk:
        return 0, []

    score, reasons = 0, []

    if len(sk) >= 3:
        score += min(len(sk), 8)
        reasons.append(f"同图{len(sk)}个烟框")

    # 竖切：两框 x 重叠 >0.6 且只有上下相邻、不互相包含
    stacked = 0
    for i in range(len(sk)):
        for j in range(i + 1, len(sk)):
            a, b = sk[i], sk[j]
            x_ov = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
            x_union = max(a[2], b[2]) - min(a[0], b[0])
            y_ov = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
            y_union = max(a[3], b[3]) - min(a[1], b[1])
            if x_union > 0 and y_union > 0 and x_ov / x_union > 0.6 and y_ov / y_union < 0.2:
                stacked += 1
    if stacked >= 2:
        score += 10
        reasons.append(f"疑似竖切{stacked}对")

    # 单框独占画面：面积过大
    areas = [(b[2] - b[0]) * (b[3] - b[1]) for b in sk]
    if max(areas) > 0.30:
        score += 8
        reasons.append(f"最大框占{max(areas)*100:.0f}%画面")

    # 与火焰框重叠
    fr = boxes.get(FIRE, [])
    if fr and any(iou(s, f) > 0.2 for s in sk for f in fr):
        score += 6
        reasons.append("烟框压住火焰")

    # 夜间弱光
    try:
        with Image.open(img_path) as im:
            brightness = ImageStat.Stat(im.convert("L").resize((64, 64))).mean[0]
        if brightness < 60:
            score += 5
            reasons.append(f"暗图{int(brightness)}")
    except Exception:
        pass

    return score, reasons


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="train")
    ap.add_argument("--top", type=int, default=24)
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for split in args.split.split(","):
        img_dir, lbl_dir = ROOT / "images" / split, ROOT / "labels" / split
        for img in sorted(img_dir.glob("*.jpg")):
            boxes = read_boxes(lbl_dir / f"{img.stem}.txt")
            if not boxes.get(SMOKE):
                continue
            score, reasons = suspicion(img, boxes)
            rows.append({
                "stem": img.stem,
                "split": split,
                "score": score,
                "reasons": "; ".join(reasons),
                "n_smoke": len(boxes[SMOKE]),
                "n_fire": len(boxes.get(FIRE, [])),
            })

    rows.sort(key=lambda r: (-r["score"], r["stem"]))
    csv_path = OUT / "smoke_suspects.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["stem", "split", "score", "reasons", "n_smoke", "n_fire"])
        w.writeheader()
        w.writerows(rows)

    print(f"含 smoke 图片 {len(rows)} 张，清单已写：{csv_path}")
    print(f"分数分布：>=20 {sum(1 for r in rows if r['score']>=20)} 张，"
          f"10-19 {sum(1 for r in rows if 10<=r['score']<20)} 张，"
          f"1-9 {sum(1 for r in rows if 0<r['score']<10)} 张，"
          f"0 {sum(1 for r in rows if r['score']==0)} 张")

    # 拼板
    picked = rows[:args.top]
    cell, cols = 260, 6
    rows_n = (len(picked) + cols - 1) // cols
    sheet = Image.new("RGB", (cell * cols, (cell + 22) * rows_n), "white")
    draw = ImageDraw.Draw(sheet)
    colors = {0: (0, 128, 255), 1: (0, 200, 0), 2: (255, 140, 0), 3: (255, 255, 0), 4: (255, 0, 0)}
    names = ["cloud", "fall", "fire", "flame", "smoke"]

    for idx, r in enumerate(picked):
        img_path = ROOT / "images" / r["split"] / f"{r['stem']}.jpg"
        boxes = read_boxes(ROOT / "labels" / r["split"] / f"{r['stem']}.txt")
        im = Image.open(img_path).convert("RGB").resize((cell, cell))
        d = ImageDraw.Draw(im)
        for c, bs in boxes.items():
            for b in bs:
                d.rectangle([b[0] * cell, b[1] * cell, b[2] * cell, b[3] * cell],
                            outline=colors[c], width=2)
        x, y = (idx % cols) * cell, (idx // cols) * (cell + 22)
        sheet.paste(im, (x, y))
        draw.text((x + 2, y + cell + 4), f"{r['stem']} s={r['score']}", fill="black")

    board = OUT / f"smoke_suspects_top{len(picked)}.jpg"
    sheet.save(board, quality=90)
    print(f"拼板已写：{board}")


if __name__ == "__main__":
    main()
