# resume.py
# 从上次保存的 last.pt 继续训练（自动找最新 run）
# VSCode 解释器选择：D:\software\Anaconda3\envs\torch241_cu124\python.exe
#
# 用法：
#   python resume.py              # 自动选「最近修改过 last.pt」的那个 run
#   python resume.py -2           # 指定 run 目录名（campus_safety_5cls-2，可只写后缀）
#   python resume.py --check      # 只做体检，不训练
#   python resume.py --list       # 列出所有可续训的 run

import csv
import datetime
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUNS = ROOT / "runs"


def read_kv(path: Path) -> dict:
    """读 args.yaml 里的一层 key: value。"""
    out = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if not line or line.startswith((" ", "\t", "#")) or ":" not in line:
            continue
        k, v = line.split(":", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def epoch_done(run: Path) -> int:
    """results.csv 去掉表头后的行数 = 已完成轮数。"""
    f = run / "results.csv"
    if not f.exists():
        return 0
    with open(f, encoding="utf-8", errors="ignore") as fp:
        return max(sum(1 for _ in fp) - 1, 0)


def last_metrics(run: Path) -> str:
    f = run / "results.csv"
    if not f.exists():
        return ""
    rows = list(csv.DictReader(open(f, encoding="utf-8", errors="ignore")))
    rows = [{k.strip(): v for k, v in r.items() if k} for r in rows]
    if not rows:
        return ""
    r = rows[-1]
    try:
        return (f"mAP50={float(r['metrics/mAP50(B)']):.3f}  "
                f"mAP50-95={float(r['metrics/mAP50-95(B)']):.3f}")
    except (KeyError, ValueError):
        return ""


def find_runs():
    """所有含 weights/last.pt 的 run 目录，按 last.pt 修改时间倒序。"""
    found = []
    if not RUNS.is_dir():
        return found
    for d in RUNS.iterdir():
        last = d / "weights" / "last.pt"
        if d.is_dir() and last.exists():
            found.append((last.stat().st_mtime, d, last))
    found.sort(key=lambda x: x[0], reverse=True)
    return found


def pick(arg: str):
    runs = find_runs()
    if not runs:
        raise FileNotFoundError(f"{RUNS} 下没有任何含 weights/last.pt 的训练结果")

    if not arg:
        return runs[0][1], runs

    # 1) 名字完全一致优先
    for _, d, _ in runs:
        if d.name == arg:
            return d, runs
    # 2) 后缀匹配：-2 / 2 → campus_safety_5cls-2
    suffix = arg if arg.startswith("-") else "-" + arg
    for _, d, _ in runs:
        if d.name.endswith(suffix):
            return d, runs
    # 3) 包含匹配
    for _, d, _ in runs:
        if arg in d.name:
            return d, runs
    raise FileNotFoundError(f"没找到匹配 '{arg}' 的 run，可用：{[d.name for _, d, _ in runs]}")


def preflight(run: Path) -> bool:
    """续训前体检：文件可否写、数据集是否存在、有没有别的进程在写。"""
    ok = True
    args = read_kv(run / "args.yaml")
    last = run / "weights" / "last.pt"
    done = epoch_done(run)
    total = int(float(args.get("epochs", 0) or 0))

    print("=" * 62)
    print(f"续训目标 : {run.name}")
    print(f"断点权重 : {last}  ({last.stat().st_size / 1e6:.1f} MB, "
          f"改于 {__import__('datetime').datetime.fromtimestamp(last.stat().st_mtime):%m-%d %H:%M})")
    print(f"已完成   : {done} / {total} 轮，剩余 {max(total - done, 0)} 轮")
    print(f"当前指标 : {last_metrics(run) or '（暂无）'}")
    print(f"关键参数 : imgsz={args.get('imgsz')} batch={args.get('batch')} "
          f"workers={args.get('workers')} cls={args.get('cls')} "
          f"patience={args.get('patience')} close_mosaic={args.get('close_mosaic')}")

    # 1) results.csv / last.pt 是否被别的程序占用（WPS、Excel 最容易踩）
    for name in ("results.csv", "weights/last.pt"):
        f = run / name
        if not f.exists():
            continue
        try:
            with open(f, "ab"):
                pass
        except PermissionError:
            print(f"[!] {name} 被其他程序占用（WPS/Excel？），请先关掉再续训")
            ok = False

    # 2) 数据集路径还在不在
    data = Path(args.get("data", "")) if args.get("data") else None
    if data and not data.exists():
        print(f"[!] 数据集配置不存在：{data}")
        ok = False

    # 3) 有没有别的进程正在写这个 run（两个进程同写一个目录会互相踩）
    #    只认「进程名是 python 且参数里确实有 train.py / resume.py 这个文件」，
    #    避免把 timeout、shell 包装层的命令行误判成训练进程。
    try:
        import psutil
        me = os.getpid()
        busy = []
        for p in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                if p.info["pid"] == me:
                    continue
                if "python" not in (p.info["name"] or "").lower():
                    continue
                args = p.info["cmdline"] or []
                if any(Path(a).name in ("train.py", "resume.py") for a in args[1:]):
                    busy.append(p.info["pid"])
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        if busy:
            print(f"[!] 还有训练进程在跑：{busy} —— 先等它结束或手动结束，否则两边同写会冲突")
            ok = False
    except ImportError:
        pass

    if done >= total:
        print(f"[!] 这个 run 已经跑完 {total} 轮了，不需要续训")
        ok = False

    print("=" * 62)
    return ok


def main():
    argv = [a for a in sys.argv[1:]]
    show_only = "--check" in argv
    argv = [a for a in argv if a not in ("--check",)]

    if "--list" in argv:
        runs = find_runs()
        if not runs:
            print("没有可续训的 run")
            return
        for _, d, last in runs:
            print(f"{d.name:<32} 已完成 {epoch_done(d):>3} 轮  {last_metrics(d)}")
        return

    arg = argv[0] if argv else ""
    run, _ = pick(arg)

    if not preflight(run):
        print("体检没通过，已中止。")
        sys.exit(1)

    if show_only:
        print("只做体检（--check），没有开始训练。")
        return

    from ultralytics import YOLO

    print(f"\n>>> 开始续训：{run.name}\n")
    model = YOLO(str(run / "weights" / "last.pt"))
    model.train(resume=True)


if __name__ == "__main__":
    main()
