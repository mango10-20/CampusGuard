# test.py
# 在测试集上评估最终采用的权重
# VSCode 解释器选择：D:\software\Anaconda3\envs\torch241_cu124\python.exe

from pathlib import Path

import torch
from ultralytics import YOLO

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "datasets" / "data.yaml"
WEIGHTS = ROOT / "models" / "campus_safety_5cls_v2_best.pt"   # 第二版（smoke 重标后）固定权重


def main():
    if not WEIGHTS.exists():
        raise FileNotFoundError(f"找不到权重：{WEIGHTS}")

    device = 0 if torch.cuda.is_available() else "cpu"
    print(f"device:  {device}")
    print(f"weights: {WEIGHTS}")

    model = YOLO(str(WEIGHTS))
    metrics = model.val(
        data=str(DATA),
        split="test",
        imgsz=800,          # 必须与训练一致，改成 640 会掉点
        batch=16,
        device=device,
        workers=0,
        project=str(ROOT / "runs"),
        name="final_v2_test",
        exist_ok=True,
    )

    print(f"mAP50:    {metrics.box.map50:.4f}")
    print(f"mAP50-95: {metrics.box.map:.4f}")


if __name__ == "__main__":
    main()
