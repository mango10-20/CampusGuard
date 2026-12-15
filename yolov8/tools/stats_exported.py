# 统计重标回填的 738 张图的标签构成（按 export_split.csv 记账）
import csv
from collections import Counter
from pathlib import Path

D = Path(r"F:\校园巡检系统\dataset\campus_safety_5cls_yolo")
CSV = Path(r"F:\校园巡检系统\dataset\smoke\export_split.csv")
NAMES = ["cloud", "fall", "fire", "flame", "smoke"]

rows = list(csv.DictReader(open(CSV, encoding="utf-8-sig")))
stem_key = [k for k in rows[0].keys() if k.strip().lower() == "stem"][0]

cls_c = Counter()
img_with = Counter()
tot = 0
missing = 0
for r in rows:
    sp = r["split"].strip()
    stem = r[stem_key].strip()
    lp = D / "labels" / sp / (stem + ".txt")
    if not lp.exists():
        missing += 1
        continue
    tot += 1
    ks = [int(l.split()[0]) for l in lp.read_text(encoding="utf-8", errors="ignore").splitlines() if l.strip()]
    for k in ks:
        cls_c[k] += 1
    for k in set(ks):
        img_with[k] += 1

print(f"导出记录 {len(rows)} 条，实际找到标签 {tot} 张，缺失 {missing}")
print("划         分:", dict(Counter(r['split'].strip() for r in rows)))
print("框   数分布:", {NAMES[k]: cls_c[k] for k in sorted(cls_c)})
print("含该类图数 :", {NAMES[k]: img_with[k] for k in sorted(img_with)})
print("无 cloud 标签的图:", tot - img_with.get(0, 0), f"/ {tot}")
