"""多路检测吞吐实测：模拟 480p 监控帧，测 end-to-end（含前后处理与 NMS）。"""
import time
import sys
import numpy as np
import torch

sys.path.insert(0, r"F:\校园巡检系统\CampusGuard\yolov8")
from ultralytics import YOLO  # noqa: E402


def bench(model, imgsz=640, bs=1, n=40, warm=10):
    frame = np.random.randint(0, 255, (480, 640, 3), dtype=np.uint8)
    inputs = [frame] * bs
    for _ in range(warm):
        model.predict(inputs, imgsz=imgsz, half=True, device=0, verbose=False)
    torch.cuda.synchronize()
    t0 = time.perf_counter()
    for _ in range(n):
        model.predict(inputs, imgsz=imgsz, half=True, device=0, verbose=False)
    torch.cuda.synchronize()
    dt = (time.perf_counter() - t0) / n
    return dt, bs / dt


def main():
    paths = {
        "通用 yolov8s": r"F:\校园巡检系统\CampusGuard\yolov8\yolov8s.pt",
        "专项 5cls": r"F:\校园巡检系统\CampusGuard\yolov8\runs\campus_safety_5cls\weights\best.pt",
    }
    models = {}
    for name, p in paths.items():
        m = YOLO(p)
        m.model.half().cuda().eval()
        models[name] = m
        print(f"[load] {name:12s} {sum(x.numel() for x in m.model.parameters()) / 1e6:.1f}M params")
    torch.cuda.synchronize()
    print(f"[vram] {torch.cuda.memory_allocated() / 1024**2:.0f} MiB 已分配 / "
          f"{torch.cuda.max_memory_allocated() / 1024**2:.0f} MiB 峰值\n")

    print(f"{'模型':<14}{'imgsz':>6}{'bs':>4}{'单批耗时ms':>12}{'等效FPS':>10}{'可支持路数@5fps':>16}")
    print("-" * 62)
    for name, m in models.items():
        for imgsz in (640, 480, 320):
            for bs in (1, 4, 8):
                dt, fps = bench(m, imgsz=imgsz, bs=bs)
                print(f"{name:<14}{imgsz:>6}{bs:>4}{dt * 1000:>12.1f}{fps:>10.1f}{fps / 5:>16.1f}")

    # 双模型串行：同一帧先过通用模型再过专项模型
    print("\n[双模型串行] 每路每帧走两遍，imgsz=640 bs=1")
    dt_a, _ = bench(models["通用 yolov8s"], imgsz=640, bs=1)
    dt_b, _ = bench(models["专项 5cls"], imgsz=640, bs=1)
    total = dt_a + dt_b
    print(f"单帧合计 {total * 1000:.1f} ms → {1 / total:.1f} FPS → 5fps/路时最多 {1 / total / 5:.1f} 路")


if __name__ == "__main__":
    main()
