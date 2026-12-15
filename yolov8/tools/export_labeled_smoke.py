# -*- coding: utf-8 -*-
"""
把「已标注完成」的 smoke 图导出到 YOLO 数据集 campus_safety_5cls_yolo。

边界规则：编号 <= 进度文件里的 last_stem 的现存图 = 已看过/已标注。
支持增量：export_split.csv 记录每张图落在哪个 split，重复运行不会把已训练过的图
在 train/val/test 之间来回挪（避免泄漏/分布漂移），只追加新标注的图。

默认只统计，加 --apply 才复制。
"""
import argparse
import csv
import json
import random
import shutil
from pathlib import Path

SRC = Path(r"F:\校园巡检系统\dataset\smoke")
DST = Path(r"F:\校园巡检系统\dataset\campus_safety_5cls_yolo")
PLAN = SRC / "export_split.csv"
CLASSES = ["cloud", "fall", "fire", "flame", "smoke"]
IMG_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def read_rows(p):
    rows = []
    if not p.exists():
        return rows
    for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        q = line.split()
        if len(q) < 5:
            continue
        try:
            rows.append((int(float(q[0])), [float(x) for x in q[1:]]))
        except ValueError:
            pass
    return rows


def load_plan():
    plan = {}
    if PLAN.exists():
        with open(PLAN, encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                plan[row["stem"]] = row["split"]
    return plan


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--upto", default=None, help="编号上界，默认取 check_progress.json 的 last_stem")
    ap.add_argument("--ratio", default="7:2:1")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--keep-empty", action="store_true", help="把空标签图当负样本一起导出")
    ap.add_argument("--apply", action="store_true", help="真正复制文件")
    args = ap.parse_args()

    state = json.loads((SRC / "check_progress.json").read_text(encoding="utf-8"))
    upto = args.upto or state["last_stem"]
    print(f"标注边界: <= {upto}（进度 {state.get('position')}/{state.get('total')}）")

    imgs = {f.stem: f for f in (SRC / "images").iterdir() if f.suffix.lower() in IMG_EXTS}
    picked = sorted([s for s in imgs if s <= upto],
                    key=lambda s: (int(s) if s.isdigit() else 0, s))
    print(f"编号 <= {upto} 的现存图: {len(picked)} 张")

    no_label, empty, per, cls_cnt = [], [], [], {}
    valid = []
    for st in picked:
        lp = SRC / "labels" / f"{st}.txt"
        if not lp.exists():
            no_label.append(st)
            continue
        rows = read_rows(lp)
        if not rows:
            empty.append(st)
            if args.keep_empty:
                valid.append(st)
            continue
        for cid, _v in rows:
            k = CLASSES[cid] if cid < len(CLASSES) else f"c{cid}"
            cls_cnt[k] = cls_cnt.get(k, 0) + 1
        per.append(len(rows))
        valid.append(st)

    print(f"可导出: {len(valid)} 张   缺标签: {len(no_label)}   空标签: {len(empty)}"
          f"{'（已作为负样本保留）' if args.keep_empty else '（已跳过）'}")
    if per:
        s = sorted(per)
        b = {"1": sum(1 for n in per if n == 1), "2": sum(1 for n in per if n == 2),
             "3~4": sum(1 for n in per if 3 <= n <= 4), ">=5": sum(1 for n in per if n >= 5)}
        print(f"框: 共 {sum(per)} 个，平均 {sum(per)/len(per):.2f}/图，中位 {s[len(s)//2]}，"
              f"最大 {max(per)}；" + "  ".join(f"{k}框={v}张" for k, v in b.items()))
    print("各类框数: " + "  ".join(f"{k}={v}" for k, v in sorted(cls_cnt.items())))
    if empty:
        print("空标签(跳过): " + ", ".join(empty))

    # ---- 增量划分 ----
    plan = load_plan()
    if plan:
        print(f"已有导出记录 {len(plan)} 张，沿用原划分")
    new = [s for s in valid if s not in plan]
    r = [int(x) for x in args.ratio.split(":")]
    random.Random(args.seed).shuffle(new)
    n = len(new)
    n_test = round(n * r[2] / sum(r))
    n_val = round(n * r[1] / sum(r))
    for i, st in enumerate(new):
        plan[st] = "test" if i < n_test else ("val" if i < n_test + n_val else "train")

    counts = {}
    for sp in plan.values():
        counts[sp] = counts.get(sp, 0) + 1
    print(f"新图 {n} 张；总划分: " + "  ".join(f"{k}={v}" for k, v in sorted(counts.items())))

    if not args.apply:
        print("\n[仅统计] 未复制。确认无误后加 --apply 执行。")
        return

    n_box = {st: len(read_rows(SRC / "labels" / f"{st}.txt")) for st in plan}
    with open(PLAN, "w", encoding="utf-8-sig", newline="") as fh:
        wr = csv.writer(fh)
        wr.writerow(["stem", "split", "n_box"])
        for st, sp in sorted(plan.items()):
            wr.writerow([st, sp, n_box.get(st, 0)])
    print(f"划分表: {PLAN}")

    copied = synced = removed = 0
    for st, sp in plan.items():
        di, dl = DST / "images" / sp, DST / "labels" / sp
        di.mkdir(parents=True, exist_ok=True)
        dl.mkdir(parents=True, exist_ok=True)
        src_img = imgs.get(st)
        src_lbl = SRC / "labels" / f"{st}.txt"
        if src_img is None or not src_lbl.exists():
            for other in ("train", "val", "test"):
                for p in (DST / "images" / other).glob(f"{st}.*"):
                    p.unlink()
                q = DST / "labels" / other / f"{st}.txt"
                if q.exists():
                    q.unlink()
            removed += 1
            continue
        dst_img = di / src_img.name
        if not dst_img.exists():
            shutil.copy2(src_img, dst_img)
            copied += 1
        shutil.copy2(src_lbl, dl / f"{st}.txt")
        synced += 1

    print(f"复制新图 {copied} 张，同步标签 {synced} 张，清理已删图 {removed} 张")
    for c in DST.rglob("*.cache"):
        c.unlink()
        print(f"删除缓存: {c.relative_to(DST)}")
    for sp in ("train", "val", "test"):
        print(f"数据集 {sp}: 图 {len(list((DST/'images'/sp).iterdir()))} 张，"
              f"标签 {len(list((DST/'labels'/sp).iterdir()))} 个")


if __name__ == "__main__":
    main()
