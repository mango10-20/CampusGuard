# restore_smoke.py
# 把 dataset/smoke 里保留下来的图片和标签复制回原数据集原来的 split。
# 被删掉的图片（图片或标签缺失）会自动跳过，不会恢复。
#
# 用法：
#   python restore_smoke.py                 # 预演，只统计不动文件
#   python restore_smoke.py --apply         # 真正复制回去
#   python restore_smoke.py --apply --default-split train   # 新增图默认放 train

import argparse
import csv
import shutil
from pathlib import Path

SRC = Path(r"F:\校园巡检系统\dataset\smoke")
DST = Path(r"F:\校园巡检系统\dataset\campus_safety_5cls_yolo")
ZOO = Path(__file__).resolve().parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--default-split", default="train", choices=["train", "val", "test"],
                    help="split_map.csv 里没有的新图放哪个 split")
    args = ap.parse_args()

    map_path = SRC / "split_map.csv"
    if not map_path.exists():
        raise SystemExit(f"找不到 {map_path}，无法判断每张图属于哪个 split")

    with open(map_path, newline="", encoding="utf-8-sig") as f:
        split_of = {row["stem"]: row["split"] for row in csv.DictReader(f)}

    keep, dropped = [], []
    for stem, split in split_of.items():
        img, lbl = SRC / "images" / f"{stem}.jpg", SRC / "labels" / f"{stem}.txt"
        (keep if img.exists() and lbl.exists() else dropped).append((stem, split, img, lbl))

    extra = [p.stem for p in (SRC / "images").glob("*.jpg") if p.stem not in split_of]

    print(f"split_map 记录 {len(split_of)} 张")
    print(f"可回填 {len(keep)} 张，已删除或残缺 {len(dropped)} 张")
    if dropped:
        print("  被跳过的示例：", ", ".join(s for s, *_ in dropped[:8]))
    if extra:
        print(f"新增图 {len(extra)} 张（不在 split_map 中），将放入 {args.default_split}：",
              ", ".join(extra[:8]))

    per_split = {}
    for _, split, _, _ in keep:
        per_split[split] = per_split.get(split, 0) + 1
    for s in ("train", "val", "test"):
        print(f"  {s}: 回填 {per_split.get(s, 0)} 张")

    if not args.apply:
        print("\n当前为预演模式，未复制任何文件。确认无误后加 --apply 执行。")
        return

    copied = 0
    for stem, split, img, lbl in keep:
        (DST / "images" / split).mkdir(parents=True, exist_ok=True)
        (DST / "labels" / split).mkdir(parents=True, exist_ok=True)
        shutil.copy2(img, DST / "images" / split / img.name)
        shutil.copy2(lbl, DST / "labels" / split / lbl.name)
        copied += 1

    for stem in extra:
        split = args.default_split
        img, lbl = SRC / "images" / f"{stem}.jpg", SRC / "labels" / f"{stem}.txt"
        if not lbl.exists():
            print(f"[跳过] 新增图缺标签：{stem}")
            continue
        (DST / "images" / split).mkdir(parents=True, exist_ok=True)
        (DST / "labels" / split).mkdir(parents=True, exist_ok=True)
        shutil.copy2(img, DST / "images" / split / img.name)
        shutil.copy2(lbl, DST / "labels" / split / lbl.name)
        copied += 1

    # 清缓存，强制下次训练重新扫描
    for cache in (DST / "labels").glob("*.cache"):
        try:
            cache.unlink()
        except Exception:
            pass

    total_img = sum(len(list((DST / "images" / s).glob("*.jpg"))) for s in ("train", "val", "test"))
    total_lbl = sum(len(list((DST / "labels" / s).glob("*.txt"))) for s in ("train", "val", "test"))
    print(f"\n回填完成：{copied} 张")
    print(f"原数据集现有：{total_img} 张图 / {total_lbl} 个标签")


if __name__ == "__main__":
    main()
