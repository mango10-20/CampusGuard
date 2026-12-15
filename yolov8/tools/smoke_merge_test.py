# -*- coding: utf-8 -*-
"""
对照实验：smoke 的框粒度 mismatch 到底扣了多少分？

对同一批 test split 图，比较四种口径：
  1) 标准 IoU0.5 一对一贪心匹配        <- mAP 用的口径，切碎必崩
  2) 单体覆盖率 IoA>=0.5：每个 GT 框是否被某个预测框盖住一半以上  <- 不要求一一对应
  3) GT 合并：同图所有 smoke GT 并成一个大框，预测最佳 IoU>=0.5  <- 模型合并了也算对
  4) 图级命中：这张图有没有任何 smoke 预测

再按「该图 GT 框数」分桶（1 / 2-4 / >=5），看指标随切碎程度怎么变。
输出 runs/smoke_analysis/merge_test.txt + per_image_merge.csv
"""
import csv
import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
SMOKE = Path(r"F:\校园巡检系统\dataset\smoke")
IMAGES, LABELS = SMOKE / "images", SMOKE / "labels"
OUT = ROOT / "runs" / "smoke_analysis"
SMOKE_CID = 4
CONF = 0.05          # 低阈值，先问"有没有看到"，再谈置信度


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
        elif len(v) > 4 and len(v) % 2 == 0:
            xs, ys = v[0::2], v[1::2]
            out.append((cid, min(xs), min(ys), max(xs), max(ys)))
    return out


def inter_area(a, b):
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * \
           max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def area(a):
    return max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])


def iou(a, b):
    i = inter_area(a, b)
    u = area(a) + area(b) - i
    return i / u if u > 0 else 0.0


def ioa(pred, gt):
    """预测框里有多少比例落在 GT 内（GT 被盖住的比例反过来算 ioa(gt,pred)）"""
    return inter_area(pred, gt) / area(gt) if area(gt) > 0 else 0.0


def union(boxes):
    if not boxes:
        return None
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def greedy_tp(gt, pred, thr):
    used = [False] * len(pred)
    tp = 0
    for g in gt:
        best, bi = thr, -1
        for j, p in enumerate(pred):
            if used[j]:
                continue
            v = iou(g, p)
            if v >= best:
                best, bi = v, j
        if bi >= 0:
            used[bi] = True
            tp += 1
    return tp


def main():
    from ultralytics import YOLO
    model = YOLO(str(ROOT / "runs/campus_safety_5cls/weights/best.pt"))

    stems = []
    with open(SMOKE / "split_map.csv", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            if row.get("split", "").strip() == "test":
                stems.append(row["stem"].strip())

    rows = []
    CH = 32
    for i in range(0, len(stems), CH):
        chunk = []
        for st in stems[i:i + CH]:
            img = next((IMAGES / f"{st}{e}" for e in (".jpg", ".JPG", ".png", ".jpeg")
                        if (IMAGES / f"{st}{e}").exists()), None)
            if img:
                chunk.append((st, img))
        if not chunk:
            continue
        res_list = model.predict([str(p) for _, p in chunk], imgsz=800, conf=CONF,
                                 iou=0.7, max_det=300, verbose=False, device="0")
        for (st, img_path), res in zip(chunk, res_list):
            h, w = res.orig_shape
            preds = []
            if res.boxes is not None and len(res.boxes):
                for (x1, y1, x2, y2), c, cf in zip(res.boxes.xyxy.cpu().numpy(),
                                                   res.boxes.cls.cpu().numpy(),
                                                   res.boxes.conf.cpu().numpy()):
                    if int(c) == SMOKE_CID:
                        preds.append((x1 / w, y1 / h, x2 / w, y2 / h, float(cf)))
            gts = [b[1:] for b in read_gt(LABELS / f"{st}.txt") if b[0] == SMOKE_CID]
            if not gts:
                continue
            pboxes = [p[:4] for p in preds]
            merged_gt = union(gts)
            merged_pred = union(pboxes)

            # 1) 标准一对一
            tp50 = greedy_tp(gts, pboxes, 0.5)
            # 2) 每个 GT 被某预测框盖住 >=50% 面积
            cov50 = sum(1 for g in gts if any(ioa(g, p) >= 0.5 for p in pboxes))
            cov30 = sum(1 for g in gts if any(ioa(g, p) >= 0.3 for p in pboxes))
            # 3) GT 合并成整团
            img_hit_merged = bool(pboxes) and max(iou(merged_gt, p) for p in pboxes) >= 0.5
            iou_union = iou(merged_gt, merged_pred) if merged_pred else 0.0
            # 命中时的最高置信度
            best_conf = 0.0
            for p in pboxes:
                if any(ioa(g, p) >= 0.3 for g in gts):
                    best_conf = max(best_conf, preds[pboxes.index(p)][4])

            rows.append({"stem": st, "n_gt": len(gts), "n_pred": len(pboxes),
                         "tp50": tp50, "cov50": cov50, "cov30": cov30,
                         "hit_merged": int(img_hit_merged),
                         "iou_union": round(iou_union, 4),
                         "best_conf": round(best_conf, 4),
                         "n_gt_5plus": int(len(gts) >= 5)})
        del res_list
        if (i // CH) % 3 == 0:
            print(f"  {min(i + CH, len(stems))}/{len(stems)}", flush=True)

    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "per_image_merge.csv", "w", encoding="utf-8-sig", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        wr.writeheader()
        wr.writerows(rows)

    def agg(sel):
        if not sel:
            return None
        n = len(sel)
        g = sum(r["n_gt"] for r in sel)
        p = sum(r["n_pred"] for r in sel)
        return {
            "n": n, "gt": g, "pred": p,
            "pr_per_img": p / n, "gt_per_img": g / n,
            "r50": sum(r["tp50"] for r in sel) / g,
            "cov50": sum(r["cov50"] for r in sel) / g,
            "cov30": sum(r["cov30"] for r in sel) / g,
            "hit_merged": sum(r["hit_merged"] for r in sel) / n,
            "iou_union": np.mean([r["iou_union"] for r in sel]),
            "conf": np.median([r["best_conf"] for r in sel]),
        }

    buckets = [("全部", rows),
               ("GT=1 框", [r for r in rows if r["n_gt"] == 1]),
               ("GT=2~4 框", [r for r in rows if 2 <= r["n_gt"] <= 4]),
               ("GT>=5 框", [r for r in rows if r["n_gt"] >= 5])]

    L = []
    L.append(f"conf>={CONF}，test split {len(rows)} 张图 / "
             f"{sum(r['n_gt'] for r in rows)} 个 GT 框")
    L.append("")
    hdr = (f"{'分组':<10}{'图数':>5}{'GT/图':>7}{'预测/图':>7}{'IoU.5召回':>10}"
           f"{'盖半率':>8}{'盖30%率':>9}{'合并后图级命中':>15}{'预测并集IoU':>12}{'命中中位conf':>13}")
    L.append(hdr)
    for name, sel in buckets:
        a = agg(sel)
        if a is None:
            continue
        L.append(f"{name:<10}{a['n']:>5}{a['gt_per_img']:>7.2f}{a['pr_per_img']:>7.2f}"
                 f"{a['r50']:>10.3f}{a['cov50']:>8.3f}{a['cov30']:>9.3f}"
                 f"{a['hit_merged']:>15.3f}{a['iou_union']:>12.3f}{a['conf']:>13.3f}")
    txt = "\n".join(L)
    print("\n" + txt)
    (OUT / "merge_test.txt").write_text(txt + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
