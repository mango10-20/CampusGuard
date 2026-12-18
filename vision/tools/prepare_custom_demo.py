"""为现场演示准备两段正式素材：复用官方检测版 + 生成只含两条规则的临时配置。

用法（仓库根目录，算法环境）：
    D:\\software\\Anaconda3\\envs\\torch241_cu124\\python.exe vision\\tools\\prepare_custom_demo.py

源视频固定在 media/cam01.mp4（火灾）与 media/cam04.mp4（摔倒），检测版直接复用
media/cam01_detect.mp4 与 media/cam04_detect.mp4（854x480 / 5fps，随正式配置一起维护），
不重复转码。生成 vision/config_custom_videos.yaml，只启用 CAM-01 fire(rule 1)
与 CAM-04 fall(rule 13)。
"""
from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]

# (摄像头编号, 原始素材, 现成检测版, 演示名)
JOBS = [
    ("CAM-01", "media/cam01.mp4", "media/cam01_detect.mp4", "第三教学楼 3F 走廊东（火灾演示）"),
    ("CAM-04", "media/cam04.mp4", "media/cam04_detect.mp4", "图书馆 1F 大厅（摔倒演示）"),
]

KEEP_RULES = {1, 13}


def prepare() -> None:
    cameras = []
    for code, source, detect, name in JOBS:
        for rel in (source, detect):
            if not (ROOT / rel).is_file():
                raise SystemExit(f"视频文件不存在：{ROOT / rel}")
        print(f"使用 {source} -> {detect}")
        cameras.append({
            "code": code,
            "name": name,
            "enabled": True,
            "source": source,
            "detect": detect,
            "fps": 5,
        })

    base = yaml.safe_load((ROOT / "vision" / "config.yaml").read_text(encoding="utf-8"))
    cfg = dict(base)
    cfg["cameras"] = cameras
    cfg["rules"] = [r for r in base["rules"] if int(r["id"]) in KEEP_RULES]
    out = ROOT / "vision" / "config_custom_videos.yaml"
    out.write_text(yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True), encoding="utf-8")
    print(f"配置已写入 {out.relative_to(ROOT)}，规则：{[(r['id'], r['eventType']) for r in cfg['rules']]}")


if __name__ == "__main__":
    prepare()
