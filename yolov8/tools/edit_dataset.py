# -*- coding: utf-8 -*-
"""
数据集标注编辑器（顺序浏览 + 进度记忆 + 框编辑 + 剔除）

在 check_dataset.py 基础上增加了框的编辑能力：
  · 选中框后拖动框身 = 移动，拖四个角 = 缩放
  · 在空白处拖拽 = 新建框（松手后再点右侧类别按钮赋类别）
  · 选中框后点右侧类别按钮 = 改这个框的类别
  · Delete/Backspace = 删除选中框
  · a 键（或右上角"清空此图所有框"按钮）= 一次删掉这张图的全部框（z 可撤销）

界面布局:
    ┌──────────────┬──────────────┐
    │              │  类别按钮列  │
    │    图片      │  cloud       │
    │              │  fall        │
    │              │  fire        │
    │              │  flame       │
    │              │  smoke       │
    └──────────────┴──────────────┘
    底部: 快捷键提示

鼠标操作:
    单击框内        选中该框（角上出现 4 个手柄）
    拖框身          移动
    拖四角手柄      缩放
    拖空白处        新建框（松手后点类别按钮定类别）
    点类别按钮      ① 有选中框 -> 改它的类别  ② 无选中框 -> 记为下次新建的默认类别
    右键            取消当前选中

键盘:
    → / 空格 / n    下一张        ← / p   上一张
    Delete / BS     删除选中的框
    a               清空这张图的全部框（可 z 撤销）
    Esc             取消选中（有选中时）/ 取消新建
    m / d           剔除 / 删除整张图（同 check_dataset.py）
    u               撤销上一次剔除
    z               撤销上一步框编辑（Ctrl+Z 也行）
    l               显示 / 隐藏 类别名
    g               跳转（图上直接输编号）
    s               保存当前这张（正常情况下自动保存，这个是手动兜底）
    q / Esc(无选中) 保存进度并退出

运行:
    python edit_dataset.py
    python edit_dataset.py --start 4330
    python edit_dataset.py --dir merged_dataset\\rejects    # 编辑 rejects 里的图
"""
import argparse
import copy
import csv
import ctypes
import datetime
import json
import os
import shutil
import sys
from ctypes import wintypes

import matplotlib
import matplotlib.image as mpimg
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon, Rectangle

# ============================== 配置区 ==============================
# 默认处理 smoke 数据集；要改别的数据集，命令行加 --dir "路径" 即可
ROOT = r"F:\校园巡检系统\dataset"

DATASET_DIR = os.path.join(ROOT, "smoke")
IMAGES_DIR = os.path.join(DATASET_DIR, "images")
LABELS_DIR = os.path.join(DATASET_DIR, "labels")
REJECTS_DIR = os.path.join(DATASET_DIR, "rejects")
REJECTS_KEEP_STRUCTURE = True
STATE_FILE = os.path.join(DATASET_DIR, "check_progress.json")
MAPPING_CSV = os.path.join(DATASET_DIR, "merge_mapping.csv")
BACKUP_DIR = os.path.join(DATASET_DIR, "label_backup")   # 原始标签备份（只存第一次）

CLASS_NAMES = ["cloud", "fall", "fire", "flame", "smoke"]
IMG_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}

LINE_WIDTH = 2.0
SELECT_WIDTH = 3.5
FONT_SIZE = 8
HANDLE_PX = 8           # 手柄边长（像素）
HIT_PX = 6              # 判定"点到了框线/手柄"的容差（像素）
MIN_BOX_PX = 4          # 新建框的最小边长（像素），太小则忽略

PALETTE = ["#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4",
           "#42d4f4", "#f032e6", "#bfef45", "#fabed4", "#469990"]
HANDLE_COLOR = "#ffffff"
HANDLE_EDGE = "#111111"

matplotlib.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
matplotlib.rcParams["axes.unicode_minus"] = False


# ------------------------------------------------------------------
# 送进回收站（同 check_dataset.py）
# ------------------------------------------------------------------
FO_DELETE = 3
FOF_ALLOWUNDO = 0x40
FOF_NOCONFIRMATION = 0x10
FOF_SILENT = 0x04
FOF_NOERRORUI = 0x400


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR), ("pTo", wintypes.LPCWSTR),
        ("fFlags", ctypes.c_uint16), ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def send_to_recycle_bin(paths):
    if os.name != "nt":
        return False
    paths = [os.path.abspath(p) for p in paths if p and os.path.exists(p)]
    if not paths:
        return False
    op = _SHFILEOPSTRUCTW()
    op.wFunc = FO_DELETE
    op.pFrom = "\0".join(paths) + "\0\0"
    op.pTo = None
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
    try:
        ret = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    except Exception:
        return False
    return ret == 0 and not op.fAnyOperationsAborted


# ------------------------------------------------------------------
# 标签读写
# ------------------------------------------------------------------
class Box:
    """一个框：类别 + 归一化坐标(xyxy)"""

    __slots__ = ("cid", "x1", "y1", "x2", "y2")

    def __init__(self, cid, x1, y1, x2, y2):
        self.cid = cid
        self.x1, self.y1, self.x2, self.y2 = x1, y1, x2, y2

    @property
    def cx(self):
        return (self.x1 + self.x2) / 2

    @property
    def cy(self):
        return (self.y1 + self.y2) / 2

    @property
    def w(self):
        return abs(self.x2 - self.x1)

    @property
    def h(self):
        return abs(self.y2 - self.y1)

    def norm(self):
        """返回标准化后的 (x1,y1,x2,y2)，保证 x1<x2、y1<y2 且裁到 [0,1]"""
        a, b = sorted((self.x1, self.x2))
        c, d = sorted((self.y1, self.y2))
        return (min(max(a, 0.0), 1.0), min(max(c, 0.0), 1.0),
                min(max(b, 0.0), 1.0), min(max(d, 0.0), 1.0))

    def to_line(self, digits=8):
        x1, y1, x2, y2 = self.norm()
        return (f"{self.cid} {(x1 + x2) / 2:.{digits}f} {(y1 + y2) / 2:.{digits}f} "
                f"{x2 - x1:.{digits}f} {y2 - y1:.{digits}f}")

    def copy(self):
        return Box(self.cid, self.x1, self.y1, self.x2, self.y2)


def read_boxes(lbl_path):
    """
    读标签，统一转成 xyxy 归一化。
    返回 (boxes, poly_flags, bad_count)；seg 多边形的框会被转成外接矩形，
    原始行会原样保留在 poly_lines 里（本编辑器只动检测框，遇到多边形会提示）。
    """
    boxes, bad, poly = [], 0, []
    if not lbl_path or not os.path.exists(lbl_path):
        return boxes, bad, poly
    with open(lbl_path, encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            p = line.strip().split()
            if not p:
                continue
            try:
                cid = int(float(p[0]))
                vals = [float(v) for v in p[1:]]
            except ValueError:
                bad += 1
                continue
            if len(vals) == 4:                                   # 检测框
                cx, cy, w, h = vals
                boxes.append(Box(cid, cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2))
            elif len(vals) > 4 and len(vals) % 2 == 0:            # 分割多边形
                xs, ys = vals[0::2], vals[1::2]
                poly.append(line.strip())
                boxes.append(Box(cid, min(xs), min(ys), max(xs), max(ys)))
            else:
                bad += 1
    return boxes, bad, poly


def backup_label(lbl_path, stem):
    """第一次编辑某张图时，把原始标签备份一份，方便回滚"""
    if not os.path.exists(lbl_path):
        return
    os.makedirs(BACKUP_DIR, exist_ok=True)
    dst = os.path.join(BACKUP_DIR, stem + ".txt")
    if not os.path.exists(dst):                 # 只备份第一次，不覆盖
        shutil.copy2(lbl_path, dst)


def save_boxes(lbl_path, boxes, poly_lines=None):
    """把框写回标签文件（切到永久标签时不再保留多边形行）"""
    lines = [b.to_line() for b in boxes]
    if poly_lines:
        lines = poly_lines + lines
    with open(lbl_path, "w", encoding="utf-8", newline="\n") as fh:
        if lines:
            fh.write("\n".join(lines) + "\n")


# ------------------------------------------------------------------
# 数据集扫描 / 进度
# ------------------------------------------------------------------
class Sample:
    __slots__ = ("stem", "img_path", "lbl_path")

    def __init__(self, stem, img_path, lbl_path):
        self.stem = stem
        self.img_path = img_path
        self.lbl_path = lbl_path

    @property
    def num(self):
        try:
            return int(self.stem)
        except ValueError:
            return -1

    @property
    def name(self):
        return os.path.basename(self.img_path)


def scan_dataset(images_dir, labels_dir):
    if not os.path.isdir(images_dir):
        sys.exit(f"[ERR] 图片目录不存在: {images_dir}")
    out = []
    for f in os.listdir(images_dir):
        stem, ext = os.path.splitext(f)
        if ext.lower() not in IMG_EXTS:
            continue
        lp = os.path.join(labels_dir, stem + ".txt")
        out.append(Sample(stem, os.path.join(images_dir, f),
                          lp if os.path.exists(lp) else None))
    out.sort(key=lambda s: (s.num, s.stem))
    return out


def load_state(path):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            pass
    return {}


def save_state(path, data):
    data["updated"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def resume_index(samples, last_stem):
    if not last_stem:
        return 0
    for i, s in enumerate(samples):
        if s.stem == last_stem:
            return i
    try:
        n = int(last_stem)
    except ValueError:
        return 0
    for i, s in enumerate(samples):
        if s.num > n:
            return i
    return len(samples) - 1


# ------------------------------------------------------------------
# 编辑器主体
# ------------------------------------------------------------------
class Editor:
    def __init__(self, samples, args, state):
        self.samples = samples
        self.args = args
        self.state = state
        self.src_map = {}
        if os.path.exists(MAPPING_CSV):
            try:
                with open(MAPPING_CSV, "r", encoding="utf-8-sig", newline="") as fh:
                    for row in csv.DictReader(fh):
                        st = os.path.splitext(row.get("new_image", ""))[0]
                        if st:
                            self.src_map[st] = row.get("source", "")
            except Exception:
                pass

        self.show_labels = not args.no_labels
        self.default_cid = 0
        self.ptr = args.start_idx if args.start is not None else resume_index(
            samples, state.get("last_stem"))
        self.rejected = list(state.get("rejected", []))
        self.deleted = list(state.get("deleted", []))
        self.removed = set(self.rejected) | set(self.deleted)

        self.boxes = []          # 当前图的框（内存态，已改但未保存的也在这）
        self.poly_lines = []     # 当前图的多边形原始行
        self.dirty = False       # 是否有未落盘的改动
        self.sel = None          # 选中框下标
        self.drag = None         # 拖拽状态 dict
        self.jump_buffer = None
        self.pending_delete = False
        self.undo_stack = []     # 框编辑撤销栈
        self.img = None
        self.img_hw = (0, 0)
        self._cached_stem = None
        self.preview = None      # 拖拽预览矩形（render 时创建）
        self._bg = None          # 静态背景快照（拖拽时复用）
        self._bg_ok = False
        self.popup = []          # 浮动类别列表
        self.popup_rects = []

        self.fig = plt.figure(figsize=(14, 8), num="数据集标注编辑器")
        self.fig.canvas.mpl_connect("key_press_event", self.on_key)
        self.fig.canvas.mpl_connect("button_press_event", self.on_press)
        self.fig.canvas.mpl_connect("button_release_event", self.on_release)
        self.fig.canvas.mpl_connect("motion_notify_event", self.on_motion)
        self.fig.canvas.mpl_connect("close_event", lambda e: self.finish())

        self.load_current()
        self.build_layout()

    # ---------------- 布局 ----------------
    def build_layout(self):
        """左侧画布 + 右侧类别按钮列 + 底部提示条 + 鼠标旁浮动类别列表"""
        self.fig.clear()
        self.ax = self.fig.add_axes([0.02, 0.10, 0.76, 0.84])
        self.tip_ax = self.fig.add_axes([0.0, 0.0, 1.0, 0.075])
        self.tip_ax.axis("off")
        self.tip_ax.set_xlim(0, 1)
        self.tip_ax.set_ylim(0, 1)

        # 右侧类别按钮列（固定位置，方便盲点）
        self.buttons = []
        n = len(CLASS_NAMES)
        top, bottom = 0.93, 0.11
        step = (top - bottom) / n
        for i, name in enumerate(CLASS_NAMES):
            y = top - (i + 1) * step
            bax = self.fig.add_axes([0.795, y + step * 0.12, 0.185, step * 0.76])
            bax.set_xticks([])
            bax.set_yticks([])
            bax.set_facecolor(PALETTE[i % len(PALETTE)])
            bax.text(0.5, 0.5, f"{i}  {name}", ha="center", va="center",
                     fontsize=12, color="white", weight="bold",
                     transform=bax.transAxes)
            bax._cid = i
            self.buttons.append(bax)

        # 右上角：一键清空此图所有框（可撤销，等价于按 a）
        self.clear_btn = self.fig.add_axes([0.795, 0.945, 0.185, 0.046])
        self.clear_btn.set_xticks([])
        self.clear_btn.set_yticks([])
        self.clear_btn.set_facecolor("#8a8a8a")
        self.clear_btn.text(0.5, 0.5, "清空此图所有框 (a)", ha="center", va="center",
                            fontsize=9, color="white", weight="bold",
                            transform=self.clear_btn.transAxes)

        # 鼠标旁浮动类别列表（拉框松手后出现）
        self.popup = []          # [(axes, patch, text, cid), ...]
        self.popup_rects = []    # 记录每个按钮的 figure 坐标范围，用于命中判定
        self._refresh_buttons()

    def _make_popup(self, fig_x, fig_y, highlight_cid):
        """
        在鼠标左侧生成一列浮动类别按钮。
        fig_x/fig_y 是鼠标位置的 figure 坐标（0~1），按钮生成在其左侧。
        """
        self._clear_popup()
        bw, bh, gap = 0.115, 0.055, 0.008
        n = len(CLASS_NAMES)
        total_h = n * bh + (n - 1) * gap
        # 整体垂直居中于鼠标
        y0 = fig_y - total_h / 2
        y0 = min(max(y0, 0.08), 0.98 - total_h)
        x0 = max(fig_x - bw - 0.012, 0.005)      # 放在鼠标左侧
        for i, name in enumerate(CLASS_NAMES):
            y = y0 + (n - 1 - i) * (bh + gap)
            bax = self.fig.add_axes([x0, y, bw, bh], zorder=50)
            bax.set_xticks([])
            bax.set_yticks([])
            bax.set_facecolor(PALETTE[i % len(PALETTE)])
            lw = 3.0 if i == highlight_cid else 0.0
            for sp in bax.spines.values():
                sp.set_linewidth(lw)
                sp.set_edgecolor("#ffffff")
            txt = bax.text(0.5, 0.5, name, ha="center", va="center",
                           fontsize=9.5, color="white", weight="bold",
                           transform=bax.transAxes)
            self.popup.append((bax, txt, i))
            self.popup_rects.append((x0, y, bw, bh, i))

    def _clear_popup(self):
        for bax, _t, _c in self.popup:
            try:
                bax.remove()
            except Exception:
                pass
        self.popup = []
        self.popup_rects = []

    def _hit_popup(self, fig_x, fig_y):
        """鼠标是否落在浮动列表的某个按钮上，返回 cid"""
        for x0, y0, bw, bh, cid in self.popup_rects:
            if x0 <= fig_x <= x0 + bw and y0 <= fig_y <= y0 + bh:
                return cid
        return None

    def _refresh_buttons(self):
        for bax in self.buttons:
            cid = bax._cid
            is_cur = (self.sel is not None and self.sel < len(self.boxes)
                      and self.boxes[self.sel].cid == cid)
            is_def = (self.default_cid == cid and self.sel is None)
            if is_cur:
                lw, ec = 4.0, "#ffffff"      # 当前选中框的类别: 白粗框
            elif is_def:
                lw, ec = 2.5, "#222222"      # 新建框的默认类别: 黑框
            else:
                lw, ec = 0.0, "none"
            for sp in bax.spines.values():
                sp.set_linewidth(lw)
                sp.set_edgecolor(ec)

    # ---------------- 载入 / 保存 ----------------
    def load_current(self):
        s = self.samples[self.ptr]
        if self._cached_stem != s.stem:
            try:
                self.img = mpimg.imread(s.img_path)
                self.img_hw = self.img.shape[:2]
                err = None
            except Exception as exc:
                self.img, self.img_hw, err = None, (1, 1), str(exc)
            self.load_err = err
            self._cached_stem = s.stem
        self.boxes, self.bad, self.poly_lines = read_boxes(s.lbl_path)
        self.dirty = False
        self.sel = None
        self.drag = None
        self.undo_stack = []

    def save_current(self, quiet=False):
        s = self.samples[self.ptr]
        if not self.dirty:
            return False
        try:
            if s.lbl_path is None:
                s.lbl_path = os.path.join(LABELS_DIR, s.stem + ".txt")
            backup_label(s.lbl_path, s.stem)
            save_boxes(s.lbl_path, self.boxes, self.poly_lines)
            self.dirty = False
            if not quiet:
                print(f"    [已保存] {os.path.basename(s.lbl_path)}  "
                      f"{len(self.boxes)} 个框")
            return True
        except Exception as exc:
            print(f"[ERR] 保存失败: {exc}")
            return False

    # ---------------- 绘制 ----------------
    def render(self):
        """完整重绘（切图、选中变化、增删框后调用）"""
        s = self.samples[self.ptr]
        ax = self.ax
        ax.clear()
        ax.set_xticks([])
        ax.set_yticks([])

        if self.img is None:
            ax.set_facecolor("#333")
            ax.set_title(f"读取失败: {s.name}\n{getattr(self, 'load_err', '')}",
                         fontsize=10, color="red")
        else:
            ax.imshow(self.img, zorder=1)
            H, W = self.img_hw
            for i, b in enumerate(self.boxes):
                self._draw_box(ax, b, i == self.sel, W, H)

            tot = len(self.boxes)
            nbad = f"  异常行 {self.bad}" if self.bad else ""
            npoly = f"  含分割多边形 {len(self.poly_lines)}" if self.poly_lines else ""
            dirty = "  ●未保存" if self.dirty else ""
            src = self.src_map.get(s.stem, "")
            ax.set_title(f"[{self.ptr + 1}/{len(self.samples)}]  {s.name}"
                         f"{'  |  来源: ' + src if src else ''}{dirty}\n"
                         f"{tot} 个框{nbad}{npoly}   默认类别: "
                         f"{CLASS_NAMES[self.default_cid]}",
                         fontsize=10)

        # 预览矩形（clear 会清掉，所以每次重新挂）
        self.preview = Rectangle((0, 0), 0, 0, fill=False, edgecolor="#00ff88",
                                 linewidth=2.2, linestyle="--", zorder=8,
                                 visible=False)
        self.ax.add_patch(self.preview)

        # 底部提示条
        self.tip_ax.clear()
        self.tip_ax.axis("off")
        self.tip_ax.set_xlim(0, 1)
        self.tip_ax.set_ylim(0, 1)
        if self.jump_buffer is not None:
            txt, col, bold = (f"跳转到第几张？ 输入: {self.jump_buffer}_   "
                              f"（回车确认 / Esc 取消）", "#0a58ca", True)
            fs = 8.5
        elif self.pending_delete:
            txt, col, bold = ("确定删除整张图？再按一次 d 确认    （按其他键取消）",
                              "#c00000", True)
            fs = 8.5
        else:
            txt = ("拖框身=移动  拖角=缩放  拖空白=新建框  Del=删框  a=清空此图所有框  "
                   "z=撤销  →/空格=下一张  ←=上一张  m=剔除  d=删整图  l=类别名  "
                   "g=跳转  q=退出")
            col, bold = "#444", False
            fs = 8.0
        self.tip_ax.text(0.5, 0.55, txt, ha="center", va="center", fontsize=fs,
                         color=col, weight="bold" if bold else "normal")

        self._refresh_buttons()
        self.fig.canvas.draw()                 # 完整重绘只在切图/选中变化时发生
        self._snapshot_bg()                    # 拍一张"静态背景"供拖拽期间复用
        if self.img is not None and not self.jump_buffer:
            print(f"[{self.ptr + 1}/{len(self.samples)}] {s.name}  "
                  f"{len(self.boxes)} 框{'  ●未保存' if self.dirty else ''}")

    def _snapshot_bg(self):
        """把当前画布存成背景图（bytes），拖拽时直接贴回，避免重绘图片"""
        try:
            self._bg = self.fig.canvas.copy_from_bbox(self.fig.bbox)
            self._bg_ok = True
        except Exception:
            self._bg_ok = False

    def _draw_box(self, ax, b, selected, W, H):
        """画单个框（含选中手柄和类别名）"""
        color = PALETTE[b.cid % len(PALETTE)]
        x1, y1, x2, y2 = b.norm()
        px, py = x1 * W, y1 * H
        pw, ph = (x2 - x1) * W, (y2 - y1) * H
        ax.add_patch(Rectangle((px, py), pw, ph, fill=False, edgecolor=color,
                               linewidth=SELECT_WIDTH if selected else LINE_WIDTH,
                               zorder=3 if selected else 2))
        if selected:
            hs = HANDLE_PX
            for hx, hy in ((px, py), (px + pw, py), (px, py + ph), (px + pw, py + ph)):
                ax.add_patch(Rectangle((hx - hs / 2, hy - hs / 2), hs, hs,
                                       facecolor=HANDLE_COLOR, edgecolor=HANDLE_EDGE,
                                       linewidth=1.0, zorder=5))
        if self.show_labels:
            name = CLASS_NAMES[b.cid] if b.cid < len(CLASS_NAMES) else f"c{b.cid}"
            ax.text(px, py, name, color="white", fontsize=FONT_SIZE,
                    va="bottom", ha="left", zorder=4,
                    bbox=dict(facecolor=color, alpha=0.85, pad=1.0, edgecolor="none"))

    def fast_preview(self, x0, y0, x1, y1, moving_box=None):
        """
        拖拽中的轻量刷新 —— 这是解决"拉框卡顿"的关键。

        做法: 先 restore_region 贴回 render 时存档的静态背景（含图片和所有框），
              再单独画一个预览矩形，最后 blit 到屏幕。
              整个过程不复用 imshow、不重建按钮、不 clear 画布。
        """
        if self.img is None or self.preview is None:
            return
        H, W = self.img_hw
        if moving_box is not None:
            px, py = moving_box[0] * W, moving_box[1] * H
            pw, ph = (moving_box[2] - moving_box[0]) * W, (moving_box[3] - moving_box[1]) * H
        else:
            px, py = min(x0, x1), min(y0, y1)
            pw, ph = abs(x1 - x0), abs(y1 - y0)

        self.preview.set_bounds(px, py, pw, ph)
        self.preview.set_visible(True)

        cv = self.fig.canvas
        if getattr(self, "_bg_ok", False):
            # 最快路径: 贴回静态背景 + 只画预览矩形 + 像素级上屏
            cv.restore_region(self._bg)
            self.ax.draw_artist(self.preview)
            cv.blit(self.fig.bbox)
        else:
            # 兜底: 后端不支持 blit（如 Agg）时正常重绘
            cv.draw_idle()

    def hide_preview(self):
        if self.preview is None:
            return
        self.preview.set_visible(False)
        if getattr(self, "_bg_ok", False):
            try:
                self.fig.canvas.restore_region(self._bg)
                self.fig.canvas.blit(self.fig.bbox)
            except Exception:
                pass

    # ---------------- 坐标换算 ----------------
    def hit_handle(self, ex, ey):
        """判断是否点在选中框的角手柄上，返回角索引 0..3"""
        if self.sel is None or self.img is None:
            return None
        H, W = self.img_hw
        b = self.boxes[self.sel]
        x1, y1, x2, y2 = b.norm()
        corners = [(x1 * W, y1 * H), (x2 * W, y1 * H),
                   (x1 * W, y2 * H), (x2 * W, y2 * H)]
        for i, (cx, cy) in enumerate(corners):
            if abs(ex - cx) <= HANDLE_PX and abs(ey - cy) <= HANDLE_PX:
                return i
        return None

    def hit_box(self, ex, ey):
        """返回点中的框下标（优先选面积最小的，方便点嵌套框）"""
        if self.img is None:
            return None
        H, W = self.img_hw
        found = []
        for i, b in enumerate(self.boxes):
            x1, y1, x2, y2 = b.norm()
            bx1, bx2 = min(x1, x2) * W - HIT_PX, max(x1, x2) * W + HIT_PX
            by1, by2 = min(y1, y2) * H - HIT_PX, max(y1, y2) * H + HIT_PX
            if bx1 <= ex <= bx2 and by1 <= ey <= by2:
                found.append((abs(bx2 - bx1) * abs(by2 - by1), i))
        if not found:
            return None
        found.sort()                       # 面积小的优先
        return found[0][1]

    def to_data(self, event):
        """把事件坐标转成图片像素坐标"""
        if event.xdata is None or event.ydata is None:
            return None
        return event.xdata, event.ydata

    # ---------------- 鼠标 ----------------
    def on_press(self, event):
        fig_x, fig_y = event.x, event.y      # figure 坐标，用于浮动列表命中判定

        # 1) 点浮动类别列表（拉框松手后出现的那个）
        if self.popup:
            cid = self._hit_popup(fig_x, fig_y)
            if cid is not None:
                self.apply_class(cid)
                return
            self._clear_popup()               # 点别处就收起列表

        # 2) 点右侧固定按钮
        if event.inaxes is getattr(self, "clear_btn", None):
            self.delete_all_boxes()
            return
        for bax in self.buttons:
            if event.inaxes is bax:
                self.apply_class(bax._cid)
                return

        if event.inaxes is not self.ax or self.img is None or self.jump_buffer is not None:
            return
        pos = self.to_data(event)
        if pos is None:
            return
        ex, ey = pos
        H, W = self.img_hw

        if event.button == 3:                      # 右键取消选中
            self.sel = None
            self.drag = None
            self.render()
            return

        # 3) 点在选中框的角手柄上 -> 缩放
        hi = self.hit_handle(ex, ey)
        if hi is not None:
            b = self.boxes[self.sel]
            x1, y1, x2, y2 = b.norm()
            anchor = {0: (x2, y2), 1: (x1, y2), 2: (x2, y1), 3: (x1, y1)}[hi]
            self.push_undo()
            self.drag = {"mode": "resize", "idx": self.sel, "anchor": anchor,
                         "x0": ex, "y0": ey}
            return

        # 4) 点在某个框里 -> 选中 + 准备移动
        bi = self.hit_box(ex, ey)
        if bi is not None:
            self.sel = bi
            b = self.boxes[bi]
            self.push_undo()
            x1, y1, x2, y2 = b.norm()
            self.drag = {"mode": "move", "idx": bi, "x0": ex, "y0": ey,
                         "orig": (x1, y1, x2, y2), "W": W, "H": H}
            self.render()                          # 选中态变化需要重绘一次
            return

        # 5) 空白处 -> 新建框（拖拽期间走轻量预览）
        self.sel = None
        self._clear_popup()
        self.drag = {"mode": "new", "x0": ex, "y0": ey, "last": (ex, ey)}
        self.render()                              # 先清掉旧的选中态/预览

    def on_motion(self, event):
        if self.drag is None or self.img is None:
            return
        pos = self.to_data(event)
        if pos is None:
            return
        ex, ey = pos
        d = self.drag
        d["last"] = (ex, ey)

        # 移动时只更新预览矩形，不做任何"判断"、不重绘图片、不重建按钮
        if d["mode"] == "new":
            self.fast_preview(d["x0"], d["y0"], ex, ey)
        elif d["mode"] == "move":
            H, W = d["H"], d["W"]
            ox1, oy1, ox2, oy2 = d["orig"]
            dx = (ex - d["x0"]) / W
            dy = (ey - d["y0"]) / H
            nx1, ny1 = ox1 + dx, oy1 + dy
            nx2, ny2 = ox2 + dx, oy2 + dy
            # 整体夹回画面内（只算一次加减，无遍历）
            if nx1 < 0:
                nx2 -= nx1; nx1 = 0.0
            if ny1 < 0:
                ny2 -= ny1; ny1 = 0.0
            if nx2 > 1:
                nx1 -= (nx2 - 1); nx2 = 1.0
            if ny2 > 1:
                ny1 -= (ny2 - 1); ny2 = 1.0
            d["pending"] = (nx1, ny1, nx2, ny2)
            self.fast_preview(0, 0, 0, 0, moving_box=(nx1, ny1, nx2, ny2))
        elif d["mode"] == "resize":
            H, W = self.img_hw
            ax_, ay_ = d["anchor"]
            x1, x2 = min(ax_, ex / W), max(ax_, ex / W)
            y1, y2 = min(ay_, ey / H), max(ay_, ey / H)
            d["pending"] = (x1, y1, x2, y2)
            self.fast_preview(0, 0, 0, 0, moving_box=(x1, y1, x2, y2))

    def on_release(self, event):
        if self.drag is None:
            return
        d = self.drag
        self.drag = None
        H, W = self.img_hw

        if d["mode"] == "new":
            # 松手后才判断：够大就建框，并弹出类别列表
            lx, ly = d["last"]
            x1, x2 = sorted((d["x0"], lx))
            y1, y2 = sorted((d["y0"], ly))
            if (x2 - x1) >= MIN_BOX_PX and (y2 - y1) >= MIN_BOX_PX:
                self.boxes.append(Box(self.default_cid,
                                      x1 / W, y1 / H, x2 / W, y2 / H))
                self.sel = len(self.boxes) - 1
                self.dirty = True
                self.render()
                # 弹出浮动类别列表，位置在鼠标左侧
                self._make_popup(event.x, event.y, self.default_cid)
                self.fig.canvas.draw_idle()
                print(f"    [新建框] 当前类别={CLASS_NAMES[self.default_cid]}"
                      f"，点鼠标左侧或右侧的类别按钮可改")
            else:
                self.hide_preview()
                self.render()
        else:
            # 移动/缩放结束：应用最终位置，落盘一次
            if d.get("pending"):
                b = self.boxes[d["idx"]]
                b.x1, b.y1, b.x2, b.y2 = d["pending"]
                self.dirty = True
            self.hide_preview()
            self.render()

    def apply_class(self, cid):
        """点类别按钮: 有选中框就改框类别，否则记为默认类别"""
        if self.sel is not None and self.sel < len(self.boxes):
            self.push_undo()
            old = self.boxes[self.sel].cid
            self.boxes[self.sel].cid = cid
            self.dirty = True
            print(f"    [改类别] {CLASS_NAMES[old]} -> {CLASS_NAMES[cid]}"
                  f"（切到下一张时写入）")
        else:
            self.default_cid = cid
            print(f"    [默认类别] {CLASS_NAMES[cid]}")
        self._clear_popup()
        self.render()

    def delete_selected_box(self):
        if self.sel is None:
            print(">>> 没有选中框（先单击一个框）")
            return
        self.push_undo()
        b = self.boxes.pop(self.sel)
        self.sel = None
        self.dirty = True
        self._clear_popup()
        print(f"    [删框] 类别={CLASS_NAMES[b.cid]}（切到下一张时写入）")

    def delete_all_boxes(self):
        """一键清空当前这张图的所有框（连带分割多边形），整步进撤销栈"""
        if not self.boxes and not self.poly_lines:
            print(">>> 这张图本来就没有框")
            return
        self.push_undo()
        n_box, n_poly = len(self.boxes), len(self.poly_lines)
        self.boxes = []
        self.poly_lines = []
        self.sel = None
        self.drag = None
        self.dirty = True
        self._clear_popup()
        self.render()
        extra = f"，含 {n_poly} 段分割多边形" if n_poly else ""
        print(f"    [清空框] 已删除 {n_box} 个框{extra}"
              f"（按 z 可撤销，切到下一张时写入标签文件）")

    # ---------------- 撤销 ----------------
    def push_undo(self):
        # 每步快照 = (框列表快照, 多边形原始行快照)，两者一起回退
        self.undo_stack.append(([b.copy() for b in self.boxes],
                                list(self.poly_lines)))
        if len(self.undo_stack) > 60:
            self.undo_stack.pop(0)

    def undo_edit(self):
        if not self.undo_stack:
            print(">>> 没有可撤销的编辑")
            return
        boxes, poly = self.undo_stack.pop()
        self.boxes = boxes
        self.poly_lines = poly
        self.sel = None
        self.dirty = True
        self._clear_popup()
        print(f"    [撤销编辑] 已回退一步，现在 {len(self.boxes)} 个框"
              f"（切到下一张时写入）")
        self.render()

    # ---------------- 剔除 / 删除整图 ----------------
    def reject_dirs(self):
        if REJECTS_KEEP_STRUCTURE:
            return (os.path.join(REJECTS_DIR, "images"),
                    os.path.join(REJECTS_DIR, "labels"))
        return REJECTS_DIR, REJECTS_DIR

    def do_reject(self):
        s = self.samples[self.ptr]
        if s.stem in self.removed:
            self.next_sample()
            return
        img_dir, lbl_dir = self.reject_dirs()
        os.makedirs(img_dir, exist_ok=True)
        os.makedirs(lbl_dir, exist_ok=True)
        try:
            if os.path.exists(s.img_path):
                shutil.move(s.img_path, os.path.join(img_dir, os.path.basename(s.img_path)))
            if s.lbl_path and os.path.exists(s.lbl_path):
                shutil.move(s.lbl_path, os.path.join(lbl_dir, os.path.basename(s.lbl_path)))
        except Exception as exc:
            print(f"[ERR] 剔除失败: {exc}")
            return
        self.rejected.append(s.stem)
        self.removed.add(s.stem)
        self.save_progress()
        print(f"    -> 已移入 rejects: {s.name}")
        self.next_sample()

    def do_undo_reject(self):
        if not self.rejected:
            print(">>> 没有可撤销的剔除记录")
            return
        stem = self.rejected[-1]
        s = next((x for x in self.samples if x.stem == stem), None)
        if s is None:
            print(f">>> 列表里找不到 {stem}")
            return
        img_dir, lbl_dir = self.reject_dirs()
        ok = False
        for src_dir, dst in ((img_dir, s.img_path),
                             (lbl_dir, s.lbl_path or
                              os.path.join(LABELS_DIR, stem + ".txt"))):
            base = os.path.basename(dst)
            src = os.path.join(src_dir, base)
            if not os.path.exists(src):
                cands = [f for f in os.listdir(src_dir)
                         if os.path.splitext(f)[0].startswith(os.path.splitext(base)[0])]
                if len(cands) == 1:
                    src = os.path.join(src_dir, cands[0])
                else:
                    continue
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.move(src, dst)
            ok = True
        if ok:
            self.rejected.pop()
            self.removed.discard(stem)
            self.ptr = self.samples.index(s)
            self._cached_stem = None
            self.load_current()
            self.save_progress()
            print(f"    -> 已移回数据集: {s.name}")
            self.render()

    def do_delete_image(self):
        s = self.samples[self.ptr]
        if s.stem in self.removed:
            self.next_sample()
            return
        targets = [p for p in (s.img_path, s.lbl_path) if p and os.path.exists(p)]
        method = "永久删除"
        if not self.args.hard_delete and send_to_recycle_bin(targets):
            method = "回收站"
        else:
            for p in targets:
                try:
                    os.remove(p)
                except OSError as exc:
                    print(f"[WARN] 删除失败 {os.path.basename(p)}: {exc}")
        self.deleted.append(s.stem)
        self.removed.add(s.stem)
        self.save_progress()
        print(f"    -> 已删除（{method}）: {s.name}")
        self.next_sample()

    # ---------------- 导航 ----------------
    def step(self, d):
        i = self.ptr + d
        while 0 <= i < len(self.samples) and self.samples[i].stem in self.removed:
            i += d
        return i if 0 <= i < len(self.samples) else None

    def goto(self, idx, save=True):
        # 切图前把上一张的改动写盘（这就是"切到下一张才保存"）
        if save and self.dirty:
            s_old = self.samples[self.ptr]
            if self.save_current(quiet=False):
                print(f"    ↑ 上一张 {s_old.stem} 的标注已写入")
        self._clear_popup()
        self.ptr = idx
        self._cached_stem = None
        self.load_current()
        self.render()

    def next_sample(self):
        i = self.step(1)
        if i is None:
            print(">>> 已经是最后一张了")
            return
        self.goto(i)

    def prev_sample(self):
        i = self.step(-1)
        if i is None:
            print(">>> 已经是第一张了")
            return
        self.goto(i)

    def save_progress(self):
        s = self.samples[self.ptr] if self.samples else None
        self.state.update({
            "last_stem": s.stem if s else "",
            "last_name": s.name if s else "",
            "position": self.ptr + 1,
            "total": len(self.samples),
            "rejected": self.rejected,
            "deleted": self.deleted,
        })
        try:
            save_state(STATE_FILE, self.state)
        except Exception as exc:
            print(f"[WARN] 进度保存失败: {exc}")

    # ---------------- 键盘 ----------------
    def on_key(self, event):
        k = event.key

        if self.jump_buffer is not None:
            if k == "enter":
                if self.jump_buffer:
                    n = int(self.jump_buffer)
                    idx = next((i for i, s in enumerate(self.samples) if s.num >= n),
                               len(self.samples) - 1)
                    self.jump_buffer = None
                    self.goto(idx)
                    print(f">>> 跳到编号 {n:06d}")
                    return
                self.jump_buffer = None
                self.render()
            elif k in ("escape", "g"):
                self.jump_buffer = None
                self.render()
            elif k == "backspace":
                self.jump_buffer = self.jump_buffer[:-1]
                self.render()
            elif k and len(k) == 1 and k.isdigit():
                self.jump_buffer += k
                self.render()
            return

        if self.pending_delete:
            if k == "d":
                self.pending_delete = False
                self.do_delete_image()
                return
            self.pending_delete = False

        if k in ("right", " ", "n", "enter"):
            self.next_sample()
        elif k in ("left", "p"):
            self.prev_sample()
        elif k in ("delete", "backspace"):
            self.delete_selected_box()
            self.render()
        elif k in ("a", "ctrl+delete"):
            self.delete_all_boxes()
        elif k in ("z", "ctrl+z"):
            self.undo_edit()
        elif k == "escape":
            if self.sel is not None or self.drag is not None:
                self.sel = None
                self.drag = None
                self.render()
            else:
                self.finish()
                plt.close(self.fig)
        elif k == "m":
            self.do_reject()
        elif k == "d":
            self.pending_delete = True
            print(">>> 再按一次 d 确认删除整张图")
            self.render()
        elif k == "u":
            self.do_undo_reject()
        elif k == "l":
            self.show_labels = not self.show_labels
            self.render()
        elif k == "s":
            self.save_current()
        elif k == "g":
            self.jump_buffer = ""
            self.render()
        elif k == "q":
            self.finish()
            plt.close(self.fig)

    # ---------------- 收尾 ----------------
    def finish(self):
        self.save_current(quiet=True)
        self.save_progress()

    def show(self):
        self.render()
        plt.show()
        self.finish()


# ------------------------------------------------------------------
def main():
    global DATASET_DIR, IMAGES_DIR, LABELS_DIR, REJECTS_DIR, STATE_FILE, MAPPING_CSV, BACKUP_DIR

    ap = argparse.ArgumentParser(description="数据集标注编辑器")
    ap.add_argument("--dir", default=DATASET_DIR, help="数据集目录")
    ap.add_argument("--start", type=int, default=None, help="从指定编号开始，如 4330")
    ap.add_argument("--reset", action="store_true", help="清空进度，从第一张开始")
    ap.add_argument("--no-labels", action="store_true", help="默认不显示类别名")
    ap.add_argument("--hard-delete", action="store_true", help="d 键永久删除（默认进回收站）")
    args = ap.parse_args()

    if os.path.abspath(args.dir) != os.path.abspath(DATASET_DIR):
        DATASET_DIR = args.dir
        IMAGES_DIR = os.path.join(DATASET_DIR, "images")
        LABELS_DIR = os.path.join(DATASET_DIR, "labels")
        REJECTS_DIR = os.path.join(DATASET_DIR, "rejects")
        STATE_FILE = os.path.join(DATASET_DIR, "check_progress.json")
        MAPPING_CSV = os.path.join(DATASET_DIR, "merge_mapping.csv")
        BACKUP_DIR = os.path.join(DATASET_DIR, "label_backup")

    samples = scan_dataset(IMAGES_DIR, LABELS_DIR)
    if not samples:
        sys.exit("[ERR] 没扫描到图片")

    state = {} if args.reset else load_state(STATE_FILE)
    if args.reset and os.path.exists(STATE_FILE):
        os.remove(STATE_FILE)

    args.start_idx = None
    if args.start is not None:
        args.start_idx = next((i for i, s in enumerate(samples) if s.num >= args.start),
                              len(samples) - 1)

    print("=" * 74)
    print(f"数据集      : {DATASET_DIR}")
    print(f"图片总数    : {len(samples)}")
    print(f"标签备份到  : {BACKUP_DIR}")
    if state.get("last_stem") and args.start is None:
        print(f"上次进度    : {state.get('position')}/{state.get('total')}  "
              f"(编号 {state['last_stem']}, {state.get('updated', '')})")
    print(f"类别        : " + "  ".join(f"{i}={n}" for i, n in enumerate(CLASS_NAMES)))
    print("鼠标        : 拖框身=移动 | 拖角=缩放 | 拖空白=新建框 | 点右侧按钮=改选中框类别")
    print("键盘        : →/空格 下一张 | ← 上一张 | Del 删框 | a 清空此图所有框 | "
          "z 撤销编辑 | m 剔除 | d 删整图 | u 撤销剔除 | l 类别名 | g 跳转 | q 退出")
    print("=" * 74)

    Editor(samples, args, state).show()


if __name__ == "__main__":
    main()
