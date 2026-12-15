# -*- coding: utf-8 -*-
"""生成对照拼板：左半是 GT=1 框的图，右半是 GT>=6 框的图（绿=GT 红=预测）"""
import csv
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
SMOKE = Path(r"F:\校园巡检系统\dataset\smoke")
IMAGES, LABELS = SMOKE / "images", SMOKE / "labels"
OUT = ROOT / "runs" / "smoke_analysis"
SMOKE_CID = 4


def read_gt(p):
    out = []
    if not p.exists():
        return out
    for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        q = line.split()
        if len(q) < 5:
            continue
        try:
            cid = int(float(q[0]))
            v = [float(x) for x in q[1:]]
        except ValueError:
            continue
        if len(v) == 4:
            cx, cy, w, h = v
            out.append((cid, cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2))
    return out


def main():
    from ultralytics import YOLO

    stems = []
    with open(SMOKE / "split_map.csv", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            if row.get("split", "").strip() == "test":
                stems.append(row["stem"].strip())

    info = []
    for st in stems:
        img = next((IMAGES / f"{st}{e}" for e in (".jpg", ".JPG", ".png")
                    if (IMAGES / f"{st}{e}").exists()), None)
        if not img:
            continue
        n = sum(1 for b in read_gt(LABELS / f"{st}.txt") if b[0] == SMOKE_CID)
        if n:
            info.append((st, img, n))

    ones = [x for x in info if x[2] == 1][:12]
    many = sorted([x for x in info if x[2] >= 6], key=lambda x: -x[2])[:12]
    pick = ones + many
    print(f"选中 {len(pick)} 张：GT=1 的 {len(ones)} 张，GT>=6 的 {len(many)} 张")

    model = YOLO(str(ROOT / "runs/campus_safety_5cls/weights/best.pt"))
    res_list = model.predict([str(p) for _, p, _ in pick], imgsz=800, conf=0.25,
                             iou=0.7, max_det=50, verbose=False, device="0")

    tiles = []
    for (st, img_path, n_gt), res in zip(pick, res_list):
        img = cv2.imread(str(img_path))
        if img is None:
            continue
        img = cv2.resize(img, (420, 315))
        h, w = img.shape[:2]
        for cid, x1, y1, x2, y2 in read_gt(LABELS / f"{st}.txt"):
            if cid != SMOKE_CID:
                continue
            cv2.rectangle(img, (int(x1 * w), int(y1 * h)), (int(x2 * w), int(y2 * h)),
                          (0, 210, 0), 2)
        n_pred = 0
        if res.boxes is not None and len(res.boxes):
            for (x1, y1, x2, y2), c in zip(res.boxes.xyxy.cpu().numpy(),
                                           res.boxes.cls.cpu().numpy()):
                if int(c) != SMOKE_CID:
                    continue
                n_pred += 1
                cv2.rectangle(img, (int(x1), int(y1)), (int(x2), int(y2)),
                              (0, 0, 255), 2)
        cv2.putText(img, f"{st}  GT={n_gt}  PRED={n_pred}", (6, 20),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 2)
        cv2.putText(img, "GT=1" if n_gt == 1 else "GT>=6", (6, 44),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)
        tiles.append(img)

    top = np.hstack(tiles[:12])
    bot = np.hstack(tiles[12:24])
    mont = np.vstack([top, bot])
    path = OUT / "gt_granularity.jpg"
    cv2.imwrite(str(path), mont, [cv2.IMWRITE_JPEG_QUALITY, 85])
    print("保存:", path, mont.shape)


if __name__ == "__main__":
    main()
