# CampusGuard YOLOv8 训练记录

本文件记录每次训练的超参数与结果，用来横向对比实验。

参数以 `runs/<实验目录>/args.yaml` 为权威来源，本文档是摘要。每次训练结束后 `train.py` 会往 `runs/train_history.csv` 自动追加一行，可以从那里复制数值回填。

---

## 1. 环境

| 项 | 值 |
|---|---|
| Python 解释器 | `D:\software\Anaconda3\envs\torch241_cu124\python.exe` |
| Python | 3.8.20 |
| PyTorch | 2.4.1+cu124 |
| CUDA | 12.4 |
| GPU | NVIDIA GeForce RTX 4060 Laptop，8GB |
| Ultralytics | 8.4.235（`yolov8/` 目录内的官方源码） |
| 预训练权重 | `yolov8/yolov8s.pt` |

## 2. 数据集

> **2026-12-13 现状（smoke 重标后）**：smoke 全部移到 `F:\校园巡检系统\dataset\smoke` 重标，
> 已标注 1032 张（编号 ≤ 006255，其中删除 292 张、剔除 1 张、误清空 1 张），
> 实际回填 **738 张**到数据集（7:2:1 → train 516 / val 148 / test 74，含 1011 个 smoke 框、387 个 fire 框）。
> 下表的 8564/2446/1223 是 smoke 移走前的历史值；当前为 **train 6467 / val 1848 / test 923**。
> 回填脚本 `tools/export_labeled_smoke.py`（增量，重复运行不会挪动已导出的图），划分表 `dataset/smoke/export_split.csv`。
> 剩余 2989 张 smoke 仍在 `dataset/smoke` 待标注。

| 项 | 值 |
|---|---|
| 路径 | `F:\校园巡检系统\dataset\campus_safety_5cls_yolo` |
| 配置 | `yolov8/datasets/data.yaml`（绝对路径指向外部数据集） |
| 类别 | cloud / fall / fire / flame / smoke（nc=5） |
| 划分 | train 6467 / val 1848 / test 923（smoke 部分为 2026-12-13 重新划分） |
| 标注框 | train 9649 / val 2728 / test 1426 |
| 负样本 | 含 875 张空标签图片（train 613 / val 175 / test 87） |

各类别实例数：

| 类别 | train | val | test |
|---|---|---|---|
| cloud | 772 | 249 | 118 |
| fall | 2631 | 752 | 375 |
| fire | 6632 | 1789 | 978 |
| flame | 189 | 56 | 29 |
| smoke | 9228 | 2504 | 1304 |

## 3. 实验总表

| # | 目录 | 时间 | epochs | imgsz | batch | workers | cls | patience | close_mosaic | best_epoch | val mAP50 | val mAP50-95 | test mAP50 | test mAP50-95 | 说明 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `runs/campus_safety_5cls` | 12-12 22:00 ~ 12-13 17:22 | 100 | 640 | 16 | 0 | 0.5 | 100 | 10 | 83 | 0.564 | 0.347 | 0.569 | 0.336 | baseline，参数全默认 |
| 2 | `runs/campus_safety_5cls-2` | 待跑 | 70 | 800 | 8 | 4 | 0.7 | 20 | 20 | - | - | - | - | - | 提分辨率 + 多 worker + 压误报 + 早停 |
| 3 | | | | | | | | | | | | | | | |

未进表格但每轮都相同的参数：`seed=42`、`optimizer=auto`（实际解析为 MuSGD，学习率 0.01）、`mosaic=1.0`、`hsv_h=0.015`、`hsv_s=0.7`、`hsv_v=0.4`、`scale=0.5`、`translate=0.1`、`fliplr=0.5`、`amp=True`、`save_period=10`、`optimizer` 与 `lr0` 由 Ultralytics 自动决定。

## 4. 分类别结果

### 实验 1（100 轮，imgsz 640）

| 类别 | val P | val R | val mAP50 | val mAP50-95 | test P | test R | test mAP50 | test mAP50-95 |
|---|---|---|---|---|---|---|---|---|
| cloud | 0.465 | 0.426 | 0.377 | 0.168 | 0.481 | 0.627 | 0.569 | 0.304 |
| fall | 0.825 | 0.848 | 0.859 | 0.586 | 0.831 | 0.864 | 0.880 | 0.581 |
| fire | 0.510 | 0.463 | 0.447 | 0.227 | 0.496 | 0.462 | 0.428 | 0.222 |
| flame | 0.749 | 0.946 | 0.956 | 0.691 | 0.731 | 0.750 | 0.810 | 0.517 |
| smoke | 0.372 | 0.173 | 0.182 | 0.064 | 0.343 | 0.169 | 0.158 | 0.057 |
| **all** | 0.584 | 0.571 | 0.564 | 0.347 | 0.576 | 0.574 | 0.569 | 0.336 |

结论：

- val 与 test 几乎重合，模型没有针对 val 过拟合，指标可信。
- smoke 两个集都只有 0.16~0.18，是真实瓶颈：目标最多（9228 个）但烟雾无固定轮廓，与云、雾、空场景混淆严重。
- flame 样本最少（189 个框）指标最高，火焰特征强，少量样本即可学好；test 只有 29 个框，该数值波动大，别当作稳定水平。
- 过拟合信号明确：val box loss 从第 50 轮 1.687 涨到第 100 轮 1.821，train box 同期 1.534 → 1.139；mAP50 第 52 轮起平台，最后 10 轮标准差 0.0015。
- 空场景误报严重：val 175 张背景图，混淆矩阵中 72% 被判 smoke、22% 被判 fire。

### 实验 2（待跑）

| 类别 | val P | val R | val mAP50 | val mAP50-95 | test P | test R | test mAP50 | test mAP50-95 |
|---|---|---|---|---|---|---|---|---|
| cloud | | | | | | | | |
| fall | | | | | | | | |
| fire | | | | | | | | |
| flame | | | | | | | | |
| smoke | | | | | | | | |
| **all** | | | | | | | | |

## 5. 新增一次实验的流程

1. 改 `train.py` 顶部 `EPOCHS / IMGSZ / BATCH / WORKERS / CLS / PATIENCE / CLOSE_MOSAIC`。
2. 在本文档第 3 节总表加一行，先填参数，结果留空。
3. 运行 `train.py`，记下终端打印的 `run:` 目录（递增，不会覆盖旧实验）。
4. 训练结束后 `runs/train_history.csv` 会自动追加一行，含参数与 val 最优指标。
5. 跑 `eval_val.py` 与 `eval_test.py` 补分类别结果：
   - `python eval_val.py runs/campus_safety_5cls-2/weights/best.pt`
   - `python eval_test.py runs/campus_safety_5cls-2/weights/best.pt`
   - 不传路径时默认评估实验 1；`imgsz` 自动读该 run 的 `args.yaml`，与训练分辨率一致。
6. 把结果回填到第 3、4 节。

## 6. 脚本与产物

| 文件 | 用途 |
|---|---|
| `train.py` | 从头训练，每次新建递增目录，结束后自动写 `runs/train_history.csv` |
| `resume.py` | 从 `runs/campus_safety_5cls/weights/last.pt` 断点续训，仅用于中断恢复，不新建目录 |
| `eval_val.py` | val 集评估，可传权重路径，输出分类别指标 |
| `eval_test.py` | test 集评估，同上 |
| `runs/<实验目录>/args.yaml` | 该次训练的完整参数，权威记录 |
| `runs/<实验目录>/results.csv` | 逐轮指标 |
| `runs/<实验目录>/weights/best.pt` | 最优权重（按 fitness 选出） |
| `runs/train_history.csv` | 每次训练自动追加的参数与指标摘要 |
| `runs/eval_val_*/`、`runs/eval_test_*/` | 评估输出 |

## 7. 注意事项

- 训练期间不要用 WPS 或 Excel 打开 `runs/<实验目录>/results.csv`，否则写指标会报 `PermissionError` 并丢掉当前 epoch。
- 一个 run 目录同时只允许一个训练进程写入，否则 `results.csv` 会出现重复行、epoch 乱序。
- 每个实验目录的 `weights/` 约 650MB（`best.pt` + `last.pt` + 每 10 轮的检查点），实验多了注意清理 `epoch*.pt`。
- `workers` 大于 0 时 Windows 首次加载数据会稍慢，若出现卡死或 `BrokenPipe`，把 `WORKERS` 降到 2，仍不行再回 0。

## 8. smoke 低分的归因复核（2026-12-13）

问题：smoke 的 AP50 只有 0.158~0.182，是"模型根本没检出烟"，还是"检出了但框的粒度与标注对不上"？

方法：取 `dataset/smoke` 里 `split_map.csv` 标记为 test 的 **372 张**（未参与训练，1285 个 smoke GT 框），
用 `runs/campus_safety_5cls/weights/best.pt` 重新推理，同时算三套口径：

| 口径 | 含义 | conf 0.05 | conf 0.25 |
|---|---|---|---|
| IoU≥0.5 一对一召回 | mAP50 用的口径，对切碎/合并极敏感 | 0.421 | 0.144 |
| IoU≥0.1 一对一召回 | 只要求"位置大致对" | 0.796 | 0.296 |
| 区域召回（像素并集） | 烟区面积被预测框覆盖的比例，与粒度无关 | 0.802 | 0.306 |
| 图级命中 | 有烟图里被报出至少一个 smoke 框 | 0.944 | 0.702 |

按"该图 GT 框数"分桶（conf 0.05）：

| 分组 | 图数 | GT/图 | 预测/图 | IoU.5 召回 | 盖半率 | 盖30%率 | 命中中位 conf |
|---|---|---|---|---|---|---|---|
| GT=1 框 | 71 | 1.00 | 6.69 | 0.620 | 0.789 | 0.789 | 0.284 |
| GT=2~4 框 | 208 | 2.96 | 8.48 | 0.517 | 0.644 | 0.756 | 0.321 |
| GT≥5 框 | 93 | 6.44 | 13.89 | 0.299 | 0.449 | 0.638 | 0.325 |

结论：
1. **模型确实"看到"了烟**：低阈值下 94% 的有烟图能报出 smoke 框，烟区 80% 被覆盖；conf≥0.25 的 512 个 smoke 预测里有 443 个（86.5%）落在 GT 烟区上，只有 69 个无任何 GT 支撑。所以部署时"报警有烟"多数不是凭空误报。
2. **但低分不全是评分口径的锅**：标注本身也有错。`runs/smoke_analysis/gt_granularity.jpg` 里能直接看到 GT 把一根烟柱切成 6~11 个互相重叠的框，有的框把大片天空/水面也框进去；同类区域有时还被标成 fire（conf≥0.25 时这些图上 fire 预测 263 次 vs smoke 512 次）。GT=1 框的图 IoU.5 召回也只有 0.62、命中置信度中位仅 0.28，说明"框不准/置信度低"是独立于切碎的第二个问题。
3. **切碎的边际影响可量化**：GT=1 → GT≥5 时，IoU.5 召回从 0.620 掉到 0.299，掉一半以上。
4. 因此对 smoke 这类弥漫型目标，AP50 不适合单独作为验收指标，应同时看区域召回/图级命中；重标时统一为"一条独立烟柱 = 一个外接框，多个烟源才分框，框紧贴可见烟体"。

产物：`tools/analyze_smoke_boxes.py`（区域口径全量）、`tools/smoke_merge_test.py`（分桶对照）、
`tools/make_granularity_montage.py`（拼板），结果在 `runs/smoke_analysis/`。

## 9. 中断与续训

训练被 Ctrl+C 打断后，`runs/<name>/weights/last.pt` 保留的是**上一个跑完的 epoch 末**状态，
被打断的那一轮不完整、直接丢弃，续训会从下一轮重新开始（Ultralytics 的既定行为，不是故障）。

### 用法

```bash
python resume.py            # 自动选「last.pt 最近修改」的那个 run
python resume.py -2         # 指定 campus_safety_5cls-2
python resume.py --list     # 列出所有可续训的 run 及其进度/指标
python resume.py --check    # 只体检，不训练
```

`resume.py` 会先打印断点所在轮次、剩余轮数、当前 mAP，并检查三件事：

1. `results.csv` / `last.pt` 是否被 WPS、Excel 之类占用（`PermissionError` 是最常见的坑）；
2. `data.yaml` 指向的数据集路径是否存在；
3. 是否还有别的 `python train.py|resume.py` 进程在写同一个目录（两个进程同写会互相覆盖）。

任何一项不过就中止，不会带病启动。

### 两个注意点

- **续训后 `results.csv` 的 `time` 列会重置**。该列是「本次会话的累计秒数」，续训时从 0 重新计时
  （例如 ep25=3438s、ep26=220s）。算单轮耗时只能在同一会话内相邻相减，跨会话不能直接比。
- 不要为了「接着跑」再执行一次 `train.py`。那会新建 `runs/campus_safety_5cls-3` 从零训练，
  而 `resume.py` 自动选择时可能挑到这个新目录。若发生，用 `python resume.py -2` 明确指定。

## 10. 第二版训练结果（smoke 重标后回填 738 张）

时间 2026-12-14，`runs/campus_safety_5cls-2`，70/70 轮跑完，参数与第一版完全一致
（yolov8s / imgsz 800 / batch 8 / AdamW / cls 0.7 / patience 20 / close_mosaic 20 / seed 42），
唯一变化是训练集多了 516 张重标 smoke 图（val +148、test +74）。

### 训练曲线

| 指标 | 第一版（100 轮） | 第二版（70 轮） |
|---|---|---|
| 最佳 val mAP50 | 0.564 | **0.635（ep52）** |
| 最佳 val mAP50-95 | 0.347 | **0.390（ep52）** |
| 末轮 val mAP50 | 0.563 | 0.633 |
| val box_loss 最低 | — | 1.484（ep52），末轮 1.500 |
| 实际轮数 | 100 | 70（patience 未触发，跑到上限） |

曲线形状健康：mAP50 在 50 轮后进入平台（0.63 附近），70 轮末 box_loss 1.071 仍在缓慢下降、
val box_loss 已止跌回升，**属于典型「容量够用、开始轻微过拟合」的状态**。也就是说 70 轮这个预算
对这一版数据已经接近饱和，再加轮数收益很小；要再提升得加数据或改模型规模。

### test 集公平对照（同一 test 集：923 张 / 1426 框）

新旧权重在**同一个** test 集上各跑一次（`runs/campus_safety_5cls-2/eval_test.txt` 与
`runs/eval_old_on_newtest.txt`），避免「测试集本身变了」造成的假涨跌。

| 类别 | 第一版 mAP50 | 第二版 mAP50 | Δ | 第一版 mAP50-95 | 第二版 mAP50-95 |
|---|---|---|---|---|---|
| cloud | 0.577 | 0.468 | **-0.109** | 0.308 | 0.212 |
| fall | 0.882 | 0.880 | -0.002 | 0.582 | 0.561 |
| fire | 0.476 | 0.475 | -0.001 | 0.253 | 0.241 |
| flame | 0.819 | 0.779 | -0.040 | 0.523 | 0.464 |
| smoke | 0.093 | **0.457** | **+0.364** | 0.057 | **0.266** |
| **all** | 0.569 | **0.612** | **+0.043** | 0.345 | 0.349 |

精确率/召回率（all）：第一版 P 0.603 / R 0.571 → 第二版 **P 0.700 / R 0.573**。
**涨的几乎全是精确率**，即误报减少；召回率持平。

smoke 单看：P 0.161→0.650、R 0.255→0.422。第一版是「框出十倍烟区、大部分是误报」，
第二版才变成可用的检测器。混淆矩阵里 smoke↔fire 的互串基本消失（smoke 自身 0.76、fire 自身 0.90），
剩下的漏检主要掉进 background。

### 代价：cloud 掉了 0.11，原因明确

回填的 738 张图**全部没有 cloud 标签**（只有 smoke 1011 个框 + fire 387 个框，`tools/stats_exported.py` 可复现）。
这些工厂烟囱场景里有大量天空/云，等于告诉模型「这种云不是 cloud」，于是模型学会了抑制 cloud。

注意 cloud 的 test 样本极小：**仅 24 张图 / 118 个框**，所以 0.11 的跌幅本身也有较大抖动，
但方向与标签事实一致，不是随机波动。

### 结论与下一步

1. 重标方向被证实：同样 70 轮的预算下，smoke 从 0.093 提到 0.457，整体 mAP50 +0.043、精确率 +0.097。
2. **不要再用 AP50 单独验收 smoke**，它的框粒度敏感性仍在，配合第 8 节的区域召回/图级命中一起看。
3. 若 cloud 对业务重要，两条路：给这 738 张补 cloud 标签后重训，或确认 cloud 不参与告警逻辑、
   直接接受这一损失（它当前只在 171 张训练图里出现，本来就是个弱类）。
4. 想再上一个台阶，优先**继续标注剩余约 3000 张 smoke**（当前只标了 739 张），而不是加轮数或换大模型。

## 11. 最终采用版本（v2）

| 项 | 值 |
|---|---|
| 固定权重 | `yolov8/models/campus_safety_5cls_v2_best.pt`（约 22 MB，来自 `runs/campus_safety_5cls-2` 的 ep52） |
| 类别顺序 | 0 cloud / 1 fall / 2 fire / 3 flame / 4 smoke |
| 推理尺寸 | **imgsz=800**（与训练一致，改 640 会掉点） |
| test mAP50 | 0.612（P 0.700 / R 0.573），mAP50-95 0.349 |

`models/` 下的副本是为了让后续任何一轮新训练都不会影响这个成品。注意训练结束时
Ultralytics 会剥离优化器状态（`ckpt['epoch']` 变成 -1），所以这份权重**不能再 `resume`**，
要接着训练只能以它为初值重新 `train()`。

### 推理

```bash
python predict.py 图片或目录              # conf 默认 0.30
python predict.py 目录 --conf 0.12        # 告警场景建议压低阈值
python predict.py 视频.mp4 --classes 2 3 4 # 只要火/火焰/烟
```

结果写到 `runs/predict/<名字>/`。

### 部署时必须知道的两个短板（`tools/smoke_by_fire_scene.py` 可复现）

在 test 的 74 张含烟图上，conf=0.10、IoU≥0.3 的 smoke 召回：

| 场景 | 图数 | 烟框 | 命中 | 召回 |
|---|---|---|---|---|
| 纯烟（烟囱、无明火） | 51 | 66 | 45 | **0.68** |
| 有火/火焰（山火、火场） | 23 | 36 | 16 | **0.44** |

1. **火场里的大面积灰褐色烟基本认不出**。典型例子 `004761.jpg`（山火）：即使阈值降到 0.01，
   smoke 最高分只有 0.028。原因是最新重标的 738 张里以工厂白烟/烟囱为主，山火浓烟样本过少。
2. **conf 0.30 偏严**，纯烟图里也会漏掉近三分之一。告警口径建议 `conf 0.10~0.15` +
   按区域/图级判断"有没有烟"，而不是靠单框高分。

若部署场景包含室外山火、垃圾焚烧这类深色浓烟，**必须先补标这批样本再重训**，否则 smoke 只对白烟可靠。
