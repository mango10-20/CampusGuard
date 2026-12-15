# CampusGuard 数据集目录

当前 `data.yaml` 指向本机已整理好的数据集：

```
F:\校园巡检系统\dataset\campus_safety_5cls_yolo
```

该目录按标准 YOLO 结构组织：

```
campus_safety_5cls_yolo/
├─ data.yaml
├─ split_summary.txt
├─ images/
│  ├─ train/
│  ├─ val/
│  └─ test/
└─ labels/
   ├─ train/
   ├─ val/
   └─ test/
```

标签用 YOLO 格式：每张图片对应一个同名 `.txt`，每行是 `class x_center y_center width height`，坐标归一化到 0-1。

`data.yaml.example` 是配置模板；当前 `data.yaml` 已经指向整理后的数据集，不需要再改。

运行环境使用指定 Anaconda 环境：

```
D:\software\Anaconda3\envs\torch241_cu124\python.exe
```

该环境已验证：Python 3.8.20 / PyTorch 2.4.1+cu124 / CUDA 12.4 / NVIDIA GeForce RTX 4060 Laptop GPU。

在 `yolov8/` 目录下执行训练，会直接加载本仓库的 ultralytics 8.4.235，不需要再 `pip install`：

```
"D:\software\Anaconda3\envs\torch241_cu124\python.exe" -c "from ultralytics import YOLO; YOLO('yolov8n.pt').train(data='datasets/data.yaml', epochs=100, imgsz=640)"
```

训练结果默认输出到 `runs/detect/train*`。
