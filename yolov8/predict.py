# predict.py
# 用固定权重复现/演示推理：图片、图片目录或视频都可以
# 解释器：D:\software\Anaconda3\envs\torch241_cu124\python.exe
#
# 用法：
#   python predict.py F:\some\image.jpg
#   python predict.py F:\some\folder --conf 0.25
#   python predict.py F:\some\video.mp4 --classes 2 3 4      # 只留 fire/flame/smoke
#
# 输出：runs/predict/<源文件名>/ 下带框的图或视频

import argparse
import sys
from collections import Counter
from pathlib import Path

from ultralytics import YOLO

ROOT = Path(__file__).resolve().parent
WEIGHTS = ROOT / "models" / "campus_safety_5cls_v2_best.pt"
NAMES = ["cloud", "fall", "fire", "flame", "smoke"]
IMG_SUFFIX = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("source", help="图片 / 图片目录 / 视频路径")
    ap.add_argument("--conf", type=float, default=0.30)
    ap.add_argument("--imgsz", type=int, default=800, help="必须与训练一致，别改成 640")
    ap.add_argument("--classes", type=int, nargs="*", default=None,
                    help="只保留这些类，0=cloud 1=fall 2=fire 3=flame 4=smoke")
    ap.add_argument("--name", default=None, help="输出子目录名")
    args = ap.parse_args()

    src = Path(args.source)
    if not src.exists():
        sys.exit(f"路径不存在：{src}")
    if not WEIGHTS.exists():
        sys.exit(f"权重不存在：{WEIGHTS}（先跑 tools/ 里的部署准备或直接指到 runs 下的 best.pt）")

    model = YOLO(str(WEIGHTS))
    # 用路径字符串传入可以正确处理中文目录（ultralytics 内部按 str 处理）
    results = model.predict(
        source=str(src),
        imgsz=args.imgsz,
        conf=args.conf,
        classes=args.classes,
        save=True,
        project=str(ROOT / "runs" / "predict"),
        name=args.name or src.stem,
        exist_ok=True,
        verbose=False,
    )

    # 统计每张图命中情况，方便判断是"真检出"还是"零星误报"
    total = Counter()
    hit_imgs = Counter()
    for r in results:
        cls = [int(c) for c in r.boxes.cls.tolist()] if r.boxes is not None else []
        for c in cls:
            total[NAMES[c]] += 1
        for c in set(cls):
            hit_imgs[NAMES[c]] += 1

    print(f"源     : {src}")
    print(f"阈值   : conf={args.conf}  imgsz={args.imgsz}  共 {len(results)} 张/帧")
    if total:
        print("检出框 :" + "  ".join(f"{k} {v}" for k, v in total.most_common()))
        print("涉及图 :" + "  ".join(f"{k} {v}" for k, v in hit_imgs.most_common()))
    else:
        print("检出框 : 无（该阈值下没有目标）")
    print(f"结果   : {ROOT / 'runs' / 'predict' / (args.name or src.stem)}")


if __name__ == "__main__":
    main()
