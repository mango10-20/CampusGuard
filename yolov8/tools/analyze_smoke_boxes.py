# -*- coding: utf-8 -*-
"""
验证一个假设：smoke 的 AP 低，是因为「模型没看到烟」还是「看到了但框的粒度对不上」。

用 smoke 里 split==test 的那批图（没参与训练，374 张），以原始标签为 GT，
同时算两套指标：

  A. 标准 YOLO 口径（IoU>=0.5 贪心匹配）—— 这是 mAP 用的口径，对"切碎/合并"极敏感
  B. 区域口径（像素级并集重叠）—— 对粒度不敏感，只问"烟这块地方有没有被框住"

  region_recall = |GT并集 ∩ 预测并集| / |GT并集|         模型漏没漏烟区
  region_prec   = |GT并集 ∩ 预测并集| / |预测并集|         模型乱不乱框

如果 A 低而 B 高 -> 你猜的对：模型认出了烟，是标注切碎导致的评分假象。
如果 B 也低 -> 真的没检出，需要补数据/改标注。

输出: runs/smoke_analysis/
    metrics.csv        逐图指标
    summary.txt        汇总表
    montage.jpg        24 张典型图（GT 绿 / 预测红）

用法: python tools/analyze_smoke_boxes.py [--weights ...] [--conf-min 0.001]
"""
import argparse
import csv
import os
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent            # CampusGuard/yolov8
DATASET = Path(r"F:\校园巡检系统\dataset")
SMOKE = DATASET / "smoke"
IMAGES = SMOKE / "images"
LABELS = SMOKE / "labels"
SPLIT_MAP = SMOKE / "split_map.csv"
OUT = ROOT / "runs" / "smoke_analysis"

CLASS_NAMES = ["cloud", "fall", "fire", "flame", "smoke"]
SMOKE_CID = 4
GRID = 400                    # 归一化栅格分辨率（算并集面积用）
CONF_STEPS = [0.05, 0.10, 0.15, 0.25]


def read_gt(lbl_path):
    """读 YOLO 标签 -> [(cid, x1,y1,x2,y2)]，归一化 xyxy"""
    out = []
    if not lbl_path.exists():
        return out
    with open(lbl_path, encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            p = line.split()
            if len(p) < 5:
                continue
            try:
                cid = int(float(p[0]))
                vals = [float(v) for v in p[1:]]
            except ValueError:
                continue
            if len(vals) == 4:
                cx, cy, w, h = vals
                out.append((cid, cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2))
            elif len(vals) > 4 and len(vals) % 2 == 0:
                xs, ys = vals[0::2], vals[1::2]
                out.append((cid, min(xs), min(ys), max(xs), max(ys)))
    return out


def clip01(v):
    return min(max(v, 0.0), 1.0)


def raster(boxes):
    """把归一化 xyxy 框列表栅格化成布尔掩码"""
    m = np.zeros((GRID, GRID), dtype=bool)
    for x1, y1, x2, y2 in boxes:
        x1, x2 = sorted((clip01(x1), clip01(x2)))
        y1, y2 = sorted((clip01(y1), clip01(y2)))
        ix1, ix2 = int(x1 * GRID), int(np.ceil(x2 * GRID))
        iy1, iy2 = int(y1 * GRID), int(np.ceil(y2 * GRID))
        if ix2 > ix1 and iy2 > iy1:
            m[iy1:iy2, ix1:ix2] = True
    return m


def iou(a, b):
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix = max(0.0, min(ax2, bx2) - max(ax1, bx1))
    iy = max(0.0, min(ay2, by2) - max(ay1, by1))
    inter = ix * iy
    ua = (ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - inter
    return inter / ua if ua > 0 else 0.0


def greedy_match(gt, pred, thr):
    """贪心 IoU 匹配，返回 (tp, fp, fn)"""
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
    return tp, len(pred) - tp, len(gt) - tp


def load_test_stems():
    if not SPLIT_MAP.exists():
        raise SystemExit(f"[ERR] 缺少 {SPLIT_MAP}")
    stems = []
    with open(SPLIT_MAP, encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            if row.get("split", "").strip() == "test":
                stems.append(row["stem"].strip())
    return stems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--weights", default=str(ROOT / "runs/campus_safety_5cls/weights/best.pt"))
    ap.add_argument("--imgsz", type=int, default=800)
    ap.add_argument("--conf-min", type=float, default=0.001, help="预测下限（越低召回越全）")
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 张（调试用）")
    ap.add_argument("--device", default="0")
    args = ap.parse_args()

    from ultralytics import YOLO
    import cv2

    OUT.mkdir(parents=True, exist_ok=True)
    stems = load_test_stems()
    items = []
    for st in stems:
        img = next((IMAGES / f"{st}{e}" for e in (".jpg", ".JPG", ".png", ".jpeg")
                    if (IMAGES / f"{st}{e}").exists()), None)
        if img is None:
            continue
        items.append((st, img, read_gt(LABELS / f"{st}.txt")))
    if args.limit:
        items = items[:args.limit]
    print(f"测试图 {len(items)} 张（split=test，未参与训练）")

    model = YOLO(args.weights)
    paths = [str(p) for _, p, _ in items]
    results = model.predict(paths, imgsz=args.imgsz, conf=args.conf_min, iou=0.7,
                            max_det=300, verbose=False, device=args.device,
                            stream=True)

    rows = []
    cls_hits = {n: 0 for n in CLASS_NAMES}       # conf>=0.25 的预测类别计数
    for (st, img_path, gt_all), res in zip(items, results):
        boxes = res.boxes
        pred_all = []      # (cid, xyxy_norm, conf)
        if boxes is not None and len(boxes):
            h, w = res.orig_shape
            xyxy = boxes.xyxy.cpu().numpy()
            cls = boxes.cls.cpu().numpy().astype(int)
            cfs = boxes.conf.cpu().numpy()
            for (x1, y1, x2, y2), c, cf in zip(xyxy, cls, cfs):
                pred_all.append((int(c), x1 / w, y1 / h, x2 / w, y2 / h, float(cf)))

        gt_smoke = [b[1:] for b in gt_all if b[0] == SMOKE_CID]
        row = {"stem": st, "n_gt_smoke": len(gt_smoke),
               "n_gt_all": len(gt_all)}
        if not gt_smoke:
            continue
        gt_mask = raster(gt_smoke)
        gt_area = int(gt_mask.sum())
        row["gt_area"] = gt_area / (GRID * GRID)      # 归一化面积（占全图比例）

        for thr in CONF_STEPS:
            tag = f"{thr:.2f}"
            ps = [b for b in pred_all if b[0] == SMOKE_CID and b[5] >= thr]
            pboxes = [b[1:5] for b in ps]
            p_mask = raster(pboxes) if pboxes else np.zeros_like(gt_mask)
            inter = int((gt_mask & p_mask).sum())
            p_area = int(p_mask.sum())
            row[f"area_pred_{tag}"] = p_area / (GRID * GRID)
            row[f"area_inter_{tag}"] = inter / (GRID * GRID)
            tp, fp, fn = greedy_match(gt_smoke, pboxes, 0.5)
            tp1, fp1, fn1 = greedy_match(gt_smoke, pboxes, 0.1)
            tag = f"{thr:.2f}"
            row[f"pred_smoke_{tag}"] = len(pboxes)
            row[f"recall50_{tag}"] = tp / len(gt_smoke)
            row[f"recall10_{tag}"] = tp1 / len(gt_smoke)
            row[f"prec50_{tag}"] = tp / len(pboxes) if pboxes else 0.0
            row[f"region_recall_{tag}"] = inter / gt_area if gt_area else 0.0
            row[f"region_prec_{tag}"] = inter / p_area if p_area else 0.0
            row[f"img_hit_{tag}"] = 1 if pboxes else 0
            if thr == 0.25:
                row["n_pred_smoke"] = len(pboxes)
                # 任意类别（看看是不是被认成 fire/flame）
                any_boxes = [b[1:5] for b in pred_all if b[5] >= thr]
                any_mask = raster(any_boxes) if any_boxes else np.zeros_like(gt_mask)
                inter_any = int((gt_mask & any_mask).sum())
                row["area_inter_anycls"] = inter_any / (GRID * GRID)
                row["region_recall_anycls"] = (inter_any / gt_area
                                              if gt_area else 0.0)
                # 预测框有没有 GT 支撑（孤立预测 = 真误报）
                iso = 0
                for b in pboxes:
                    if not any(iou(b, g) > 0.1 for g in gt_smoke):
                        iso += 1
                row["n_pred_unsupported"] = iso
        for b in pred_all:
            if b[5] >= 0.25:
                cls_hits[CLASS_NAMES[b[0]]] = cls_hits.get(CLASS_NAMES[b[0]], 0) + 1
        row["img_path"] = str(img_path)
        rows.append(row)

    # ---------------- 逐图 CSV ----------------
    keys = ["stem", "n_gt_smoke", "n_gt_all", "n_pred_smoke", "n_pred_unsupported",
            "region_recall_0.25", "region_prec_0.25", "region_recall_anycls",
            "recall50_0.25", "recall10_0.25", "img_hit_0.25", "img_path"]
    all_keys = keys + [k for r in rows for k in r if k not in keys]
    seen, cols = set(), []
    for k in all_keys:
        if k not in seen:
            seen.add(k)
            cols.append(k)
    with open(OUT / "metrics.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    # ---------------- 汇总 ----------------
    n = len(rows)
    sum_gt = sum(r["n_gt_smoke"] for r in rows)
    lines = []
    lines.append(f"图数(含 smoke GT): {n}     GT 框总数: {sum_gt}    "
                 f"平均每图 {sum_gt / max(n, 1):.2f} 个框")
    gts = [r["n_gt_smoke"] for r in rows]
    lines.append(f"GT 框数分布: min={min(gts)} 中位={int(np.median(gts))} max={max(gts)}   "
                 f">=5 框的图: {sum(1 for g in gts if g >= 5)} 张 "
                 f"({sum(1 for g in gts if g >= 5) / max(n,1)*100:.1f}%)")
    lines.append("")
    lines.append(f"{'conf':>6} {'预测框/图':>9} {'IoU.5召回':>10} {'IoU.1召回':>10} "
                 f"{'区域召回':>9} {'区域精确':>9} {'图级命中':>9}")
    for thr in CONF_STEPS:
        tag = f"{thr:.2f}"
        n_pred = sum(r[f"pred_smoke_{tag}"] for r in rows)
        rec50 = sum(r[f"recall50_{tag}"] * r["n_gt_smoke"] for r in rows) / sum_gt
        rec10 = sum(r[f"recall10_{tag}"] * r["n_gt_smoke"] for r in rows) / sum_gt
        inter_sum = sum(r[f"area_inter_{tag}"] for r in rows)
        pred_sum = sum(r[f"area_pred_{tag}"] for r in rows)
        gt_sum = sum(r["gt_area"] for r in rows)
        rr = inter_sum / gt_sum if gt_sum else 0.0
        rp = inter_sum / pred_sum if pred_sum else 0.0
        lines.append(f"{thr:>6.2f} {n_pred / max(n,1):>9.2f} {rec50:>10.3f} "
                     f"{rec10:>10.3f} {rr:>9.3f} {rp:>9.3f} "
                     f"{sum(r['img_hit_' + tag] for r in rows) / max(n,1):>9.3f}")
    gt_sum = sum(r["gt_area"] for r in rows)
    rr_any = sum(r["area_inter_anycls"] for r in rows if "area_inter_anycls" in r)
    rr_any = (rr_any / gt_sum) if gt_sum else 0.0
    iso = sum(r["n_pred_unsupported"] for r in rows)
    n_pred25 = sum(r["n_pred_smoke"] for r in rows)
    lines.append("")
    lines.append(f"任意类别(conf>=0.25)的区域召回: {rr_any:.3f}   "
                 f"（对比只算 smoke 类）")
    lines.append(f"conf>=0.25 的 smoke 预测共 {n_pred25} 个，其中 "
                 f"{n_pred25 - iso} 个有 GT 重叠(IoU>0.1)，{iso} 个无任何 GT 支撑")
    lines.append(f"conf>=0.25 各类预测计数: " +
                 "  ".join(f"{k}={v}" for k, v in cls_hits.items()))
    txt = "\n".join(lines)
    print("\n" + txt)
    (OUT / "summary.txt").write_text(txt + "\n", encoding="utf-8")

    # ---------------- 拼板：IoU.5 全错但区域召回高的典型图 ----------------
    cand = [r for r in rows if r["recall50_0.25"] < 0.3 and r["region_recall_0.25"] > 0.35]
    cand.sort(key=lambda r: -r["region_recall_0.25"])
    pick = cand[:24] if len(cand) >= 24 else (cand + rows)[:24]
    if pick:
        tiles = []
        for r in pick:
            img = cv2.imread(r["img_path"])
            if img is None:
                continue
            img = cv2.resize(img, (480, 360))
            h, w = img.shape[:2]
            gt = read_gt(LABELS / f"{r['stem']}.txt")
            for cid, x1, y1, x2, y2 in gt:
                if cid != SMOKE_CID:
                    continue
                cv2.rectangle(img, (int(x1 * w), int(y1 * h)), (int(x2 * w), int(y2 * h)),
                              (0, 200, 0), 2)
            res = model.predict(img, imgsz=args.imgsz, conf=0.25, verbose=False,
                                device=args.device)[0]
            if res.boxes is not None:
                for (x1, y1, x2, y2), c, cf in zip(res.boxes.xyxy.cpu().numpy(),
                                                   res.boxes.cls.cpu().numpy(),
                                                   res.boxes.conf.cpu().numpy()):
                    if int(c) != SMOKE_CID:
                        continue
                    cv2.rectangle(img, (int(x1), int(y1)), (int(x2), int(y2)),
                                  (0, 0, 255), 2)
                    cv2.putText(img, f"{cf:.2f}", (int(x1), max(int(y1) - 4, 10)),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 1)
            cv2.putText(img, f"{r['stem']} gt{int(r['n_gt_smoke'])} "
                             f"pr{int(r['n_pred_smoke'])} R{r['region_recall_0.25']:.2f}",
                        (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 0), 1)
            tiles.append(img)
        while len(tiles) % 6 and tiles:
            tiles.append(np.zeros_like(tiles[0]))
        mont = np.vstack([np.hstack(tiles[i:i + 6]) for i in range(0, len(tiles), 6)])
        cv2.imwrite(str(OUT / "montage.jpg"), mont, [cv2.IMWRITE_JPEG_QUALITY, 88])
        print(f"\n拼板: {OUT / 'montage.jpg'} （绿=GT，红=预测，{len(pick)} 张）")


if __name__ == "__main__":
    main()
