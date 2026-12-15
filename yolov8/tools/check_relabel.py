# -*- coding: utf-8 -*-
"""抽 12 张已标注图看 GT 质量：4 张单框 + 4 张双框 + 4 张多框"""
import csv
import json
import random
from pathlib import Path

import cv2
import numpy as np

SRC = Path(r"F:\校园巡检系统\dataset\smoke")
OUT = Path(r"F:\校园巡检系统\CampusGuard\yolov8\runs\smoke_analysis")
SMOKE_CID = 4
COLORS = {0: (200, 120, 0), 1: (0, 160, 200), 2: (0, 0, 230), 3: (180, 0, 180), 4: (0, 210, 0)}


def imread_u(path):
    """中文路径安全读取（cv2.imread 不支持非 ASCII 路径）"""
    try:
        buf = np.fromfile(str(path), dtype=np.uint8)
        return cv2.imdecode(buf, cv2.IMREAD_COLOR)
    except Exception:
        return None


def read_rows(p):
    rows = []
    if not p.exists():
        return rows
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
            rows.append((cid, cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2))
    return rows


def main():
    state = json.loads((SRC / "check_progress.json").read_text(encoding="utf-8"))
    upto = state["last_stem"]
    imgs = {f.stem: f for f in (SRC / "images").iterdir()
            if f.suffix.lower() in {".jpg", ".jpeg", ".png"}}
    pick_by = {1: [], 2: [], 5: []}
    for st in sorted([s for s in imgs if s <= upto], key=lambda s: (int(s), s)):
        rows = read_rows(SRC / "labels" / f"{st}.txt")
        if not rows:
            continue
        n = len(rows)
        if n == 1:
            pick_by[1].append(st)
        elif n == 2:
            pick_by[2].append(st)
        elif n >= 5:
            pick_by[5].append(st)

    rnd = random.Random(7)
    chosen = []
    for k, cnt in ((1, 4), (2, 4), (5, 4)):
        pool = pick_by[k]
        chosen += [(s, k) for s in rnd.sample(pool, min(cnt, len(pool)))]

    tiles = []
    for st, k in chosen:
        img = imread_u(imgs[st])
        if img is None:
            continue
        img = cv2.resize(img, (400, 300))
        h, w = img.shape[:2]
        rows = read_rows(SRC / "labels" / f"{st}.txt")
        for cid, x1, y1, x2, y2 in rows:
            cv2.rectangle(img, (int(x1 * w), int(y1 * h)), (int(x2 * w), int(y2 * h)),
                          COLORS.get(cid, (255, 255, 255)), 2)
        cv2.putText(img, f"{st} n={len(rows)}", (6, 18), cv2.FONT_HERSHEY_SIMPLEX,
                    0.5, (0, 255, 255), 1)
        tiles.append(img)
    if not tiles:
        print("没有成功读取的图")
        return
    while len(tiles) % 4:
        tiles.append(np.zeros_like(tiles[0]))
    rows_img = [np.hstack(tiles[i:i + 4]) for i in range(0, len(tiles), 4)]
    mont = np.vstack(rows_img)
    p = OUT / "relabel_check.jpg"
    ok, buf = cv2.imencode('.jpg', mont, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
    p.write_bytes(buf.tobytes()) if ok else print('imencode failed')
    print("保存:", p, "| 绿=smoke 红=fire 蓝=cloud 紫=flame 青=fall")


if __name__ == "__main__":
    main()
