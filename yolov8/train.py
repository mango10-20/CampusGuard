# train.py
# VSCode 解释器选择：D:\software\Anaconda3\envs\torch241_cu124\python.exe
#
# 每次运行都会新建一个递增目录，不会覆盖已有结果：
#   runs/campus_safety_5cls   第一次
#   runs/campus_safety_5cls-2 第二次
#   runs/campus_safety_5cls-3 第三次 ...
# 想接着上次中断的训练继续，请用 resume.py，不要用本脚本。
#
# 训练结束后会自动把关键参数和最优指标追加到 runs/train_history.csv，
# 便于回填 TRAINING.md 的实验记录。

import csv
import datetime
from pathlib import Path

import torch
from ultralytics import YOLO

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "datasets" / "data.yaml"
PROJECT = ROOT / "runs"
RUN_NAME = "campus_safety_5cls"

# ---- 超参数：改这里，改完同步更新 TRAINING.md 的实验表 ----
EPOCHS = 70          # 第 1 轮 100 轮在 50 轮后已平台，后 40 轮只拉大 gap
IMGSZ = 800          # 640 -> 800，烟雾/火焰边缘偏小
BATCH = 8            # 分辨率提高后降 batch，8GB 显存留余量
WORKERS = 4          # 0 -> 4，缓解 GPU 等数据导致的利用率锯齿
CLS = 0.7            # 0.5 -> 0.7，压制空场景误报
PATIENCE = 20        # 连续 20 轮无提升则早停
CLOSE_MOSAIC = 20    # 最后 20 轮关闭 mosaic
# ----------------------------------------------------------


def next_run_name(project: Path, base: str) -> str:
    """返回一个未被占用的运行目录名：base、base-2、base-3 ..."""
    project.mkdir(parents=True, exist_ok=True)
    if not (project / base).exists():
        return base
    index = 2
    while (project / f"{base}-{index}").exists():
        index += 1
    return f"{base}-{index}"


def write_history(run_dir: Path):
    """把本次训练的参数与 val 最优指标追加到 runs/train_history.csv"""
    results = run_dir / "results.csv"
    if not results.exists():
        print("未找到 results.csv，跳过历史记录")
        return

    rows = list(csv.DictReader(open(results, newline="", encoding="utf-8")))
    rows = [{k.strip(): v for k, v in r.items() if k} for r in rows]
    if not rows:
        print("results.csv 为空，跳过历史记录")
        return

    def get(row, key):
        try:
            return float(row[key])
        except (KeyError, ValueError):
            return float("nan")

    best = max(rows, key=lambda r: get(r, "metrics/mAP50-95(B)"))
    record = {
        "time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "run": run_dir.name,
        "epochs": EPOCHS,
        "imgsz": IMGSZ,
        "batch": BATCH,
        "workers": WORKERS,
        "cls": CLS,
        "patience": PATIENCE,
        "close_mosaic": CLOSE_MOSAIC,
        "best_epoch": int(float(best["epoch"])),
        "mAP50": f"{get(best, 'metrics/mAP50(B)'):.4f}",
        "mAP50-95": f"{get(best, 'metrics/mAP50-95(B)'):.4f}",
        "best_pt": str(run_dir / "weights" / "best.pt"),
    }

    history = PROJECT / "train_history.csv"
    exists = history.exists()
    with open(history, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(record.keys()))
        if not exists:
            writer.writeheader()
        writer.writerow(record)
    print(f"历史记录已追加：{history}")


def main():
    if not DATA.exists():
        raise FileNotFoundError(f"找不到数据集配置：{DATA}")
    if CLOSE_MOSAIC >= EPOCHS:
        raise ValueError(f"close_mosaic({CLOSE_MOSAIC}) 必须小于 epochs({EPOCHS})")

    device = 0 if torch.cuda.is_available() else "cpu"
    run_name = next_run_name(PROJECT, RUN_NAME)

    print(f"device: {device}")
    print(f"data:   {DATA}")
    print(f"run:    {PROJECT / run_name}（历史目录保留，不覆盖）")
    print(f"params: epochs={EPOCHS} imgsz={IMGSZ} batch={BATCH} workers={WORKERS} "
          f"cls={CLS} patience={PATIENCE} close_mosaic={CLOSE_MOSAIC}")

    try:
        model = YOLO(str(ROOT / "yolov8s.pt"))
        print("model:  yolov8s.pt（预训练权重）")
    except Exception as exc:
        print(f"预训练权重加载失败：{exc}")
        print("改用内置 yolov8s.yaml 从头训练。若要使用预训练，请手动下载 yolov8s.pt 放到项目根目录。")
        model = YOLO("yolov8s.yaml")

    model.train(
        data=str(DATA),
        epochs=EPOCHS,
        imgsz=IMGSZ,
        batch=BATCH,
        workers=WORKERS,
        cls=CLS,
        patience=PATIENCE,
        close_mosaic=CLOSE_MOSAIC,
        device=device,
        seed=42,
        project=str(PROJECT),
        name=run_name,
        exist_ok=False,
        save_period=10,
        cache=False,
    )

    print(f"\n训练结束，结果保存在：{model.trainer.save_dir}")
    print(f"最优权重：{Path(model.trainer.save_dir) / 'weights' / 'best.pt'}")
    write_history(Path(model.trainer.save_dir))


if __name__ == "__main__":
    main()
