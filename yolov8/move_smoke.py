# move_smoke.py
# 把 YOLO 数据集中所有含 smoke(class 4) 的图片与标签移出到 dataset/smoke，
# 原数据集对应位置不再保留这些文件。
#
# 用法：
#   python move_smoke.py            # 只统计，不动文件
#   python move_smoke.py --apply    # 真正移动
#
# 目录结构：
#   dataset/smoke/
#   ├─ images/           3733 张含 smoke 的图（扁平存放，文件名不变）
#   ├─ labels/           对应的完整标签文件
#   └─ split_map.csv     stem -> 原 split，回填时按它恢复
#
# 同盘移动走 os.rename，不复制、不产生第二份数据。

import argparse
import csv
import os
from pathlib import Path

SRC = Path(r"F:\校园巡检系统\dataset\campus_safety_5cls_yolo")
DST = Path(r"F:\校园巡检系统\dataset\smoke")
SPLITS = ("train", "val", "test")
SMOKE = 4


def classes_of(label_path: Path):
    return {
        int(line.split()[0])
        for line in label_path.read_text(encoding="utf-8", errors="ignore").splitlines()
        if line.strip()
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真正移动文件")
    args = ap.parse_args()

    plan = []
    for split in SPLITS:
        for lp in sorted((SRC / "labels" / split).glob("*.txt")):
            if SMOKE in classes_of(lp):
                img = SRC / "images" / split / f"{lp.stem}.jpg"
                if img.exists():
                    plan.append((split, lp.stem, img, lp))
                else:
                    print(f"[警告] 缺图，跳过：{img}")

    stems = [p[1] for p in plan]
    per_split = {s: sum(1 for p in plan if p[0] == s) for s in SPLITS}
    print(f"源数据集：{SRC}")
    print(f"目标目录：{DST}")
    print(f"待移动：{len(plan)} 张（train {per_split['train']} / val {per_split['val']} / test {per_split['test']}）")
    print(f"重名检查：{len(stems)} 张，唯一 {len(set(stems))} 个，重复 {len(stems) - len(set(stems))}")

    if not args.apply:
        print("\n当前为统计模式，未移动任何文件。确认无误后加 --apply 执行。")
        return

    if len(stems) != len(set(stems)):
        raise SystemExit("存在重名文件，已中止。请先排查。")

    (DST / "images").mkdir(parents=True, exist_ok=True)
    (DST / "labels").mkdir(parents=True, exist_ok=True)

    moved = 0
    for split, stem, img, lp in plan:
        for src, folder in ((img, "images"), (lp, "labels")):
            target = DST / folder / src.name
            if target.exists():
                raise SystemExit(f"目标已存在，已中止：{target}")
            os.replace(src, target)  # 同盘 rename
        moved += 1
        if moved % 500 == 0:
            print(f"  已移动 {moved} 张")

    with open(DST / "split_map.csv", "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["stem", "split"])
        writer.writerows((stem, split) for split, stem, _, _ in plan)

    # 清掉标签缓存，避免回填后沿用旧缓存
    for cache in (SRC / "labels").glob("*.cache"):
        try:
            cache.unlink()
            print(f"已删除缓存：{cache.name}")
        except Exception as exc:
            print(f"缓存删除失败（可手动删）：{cache} {exc}")

    left_img = sum(len(list((SRC / "images" / s).glob("*.jpg"))) for s in SPLITS)
    left_lbl = sum(len(list((SRC / "labels" / s).glob("*.txt"))) for s in SPLITS)
    print(f"\n移动完成：{moved} 张")
    print(f"smoke/images {len(list((DST / 'images').glob('*.jpg')))} 张，"
          f"smoke/labels {len(list((DST / 'labels').glob('*.txt')))} 个")
    print(f"原数据集剩余：{left_img} 张图 / {left_lbl} 个标签")


if __name__ == "__main__":
    main()
