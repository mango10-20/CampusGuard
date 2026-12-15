# eval_test.py
# 在 test 集上评估 best.pt，输出分类别 P / R / mAP50 / mAP50-95
# VSCode 解释器：D:\software\Anaconda3\envs\torch241_cu124\python.exe
#
# 默认评估第 1 轮（runs/campus_safety_5cls）的 best.pt。
# 评估别的实验，命令行传权重路径即可：
#   python eval_test.py runs/campus_safety_5cls-2/weights/best.pt
# imgsz 会自动读该 run 的 args.yaml，与训练时保持一致。

import sys
from pathlib import Path

from ultralytics import YOLO

ROOT = Path(__file__).resolve().parent
DEFAULT_WEIGHT = ROOT / "runs" / "campus_safety_5cls" / "weights" / "best.pt"
DATA = ROOT / "datasets" / "data.yaml"


def train_imgsz(weight: Path) -> int:
    """从训练目录的 args.yaml 读取 imgsz，读不到就退回 640"""
    args = weight.parent.parent / "args.yaml"
    if args.exists():
        for line in args.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.strip().startswith("imgsz:"):
                try:
                    return int(float(line.split(":", 1)[1].strip()))
                except ValueError:
                    break
    return 640


def main():
    weight = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_WEIGHT
    if not weight.exists():
        raise FileNotFoundError(f"找不到权重：{weight}")

    imgsz = train_imgsz(weight)
    print(f"weight: {weight}", flush=True)
    print(f"split:  test", flush=True)
    print(f"imgsz:  {imgsz}", flush=True)

    model = YOLO(str(weight))
    metrics = model.val(
        data=str(DATA),
        split="test",
        device=0,
        imgsz=imgsz,
        batch=16,
        plots=False,
        verbose=False,
        project=str(ROOT / "runs"),
        name=f"eval_test_{weight.parent.parent.name}",
        exist_ok=True,
    )

    box = metrics.box
    names = model.names
    print("\n=== per-class (test) ===")
    print(f"{'class':<8}{'P':>8}{'R':>8}{'mAP50':>9}{'mAP50-95':>10}")
    for i, cls_idx in enumerate(box.ap_class_index):
        print(f"{names[int(cls_idx)]:<8}{box.p[i]:8.3f}{box.r[i]:8.3f}{box.ap50[i]:9.3f}{box.ap[i]:10.3f}")
    print(f"{'all':<8}{box.mp:8.3f}{box.mr:8.3f}{box.map50:9.3f}{box.map:10.3f}")
    print(f"\nsave_dir: {metrics.save_dir}")


if __name__ == "__main__":
    main()
