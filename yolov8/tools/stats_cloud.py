# 统计 cloud 标签在数据集里的分布：删掉 cloud 会牵动多少图
from pathlib import Path
from collections import Counter

D = Path(r"F:\校园巡检系统\dataset\campus_safety_5cls_yolo")
NAMES = ["cloud", "fall", "fire", "flame", "smoke"]

for sp in ("train", "val", "test"):
    only_cloud = 0
    cloud_mixed = 0
    cloud_boxes = 0
    empty_after = 0
    total = 0
    for f in (D / "labels" / sp).glob("*.txt"):
        total += 1
        cls = [int(l.split()[0]) for l in f.read_text(encoding="utf-8", errors="ignore").splitlines() if l.strip()]
        if not cls:
            continue
        n_cloud = sum(1 for c in cls if c == 0)
        if n_cloud == 0:
            continue
        cloud_boxes += n_cloud
        if n_cloud == len(cls):
            only_cloud += 1
        else:
            cloud_mixed += 1
    # 删掉 cloud 后变成空标签的图数 = only_cloud
    print(f"{sp:6s} 总图 {total:5d} | cloud 框 {cloud_boxes:4d} | 纯 cloud 图 {only_cloud:4d} "
          f"| cloud+其他 {cloud_mixed:3d} | 删 cloud 后新增空标签 {only_cloud} 张")

# 有 smoke 的图里，有多少同时带 cloud 标签
print()
for sp in ("train", "val", "test"):
    both = 0
    smoke_imgs = 0
    for f in (D / "labels" / sp).glob("*.txt"):
        cls = {int(l.split()[0]) for l in f.read_text(encoding="utf-8", errors="ignore").splitlines() if l.strip()}
        if 4 in cls:
            smoke_imgs += 1
            if 0 in cls:
                both += 1
    print(f"{sp:6s} 含 smoke 图 {smoke_imgs:4d}，其中同时标了 cloud {both:3d} 张")
