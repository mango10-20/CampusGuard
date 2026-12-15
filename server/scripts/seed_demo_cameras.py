"""生成演示用摄像头缩略图占位图：6 张 SVG 并回填 camera.thumb_path。

用法（在 server/ 目录下）：python scripts/seed_demo_cameras.py
幂等：camera.thumb_path 非空则跳过（不覆盖手工配置），文件不存在或已存在都重写占位图；
不改动摄像头其他字段，也不影响 seed_demo_events / seed_demo_tasks / seed_demo_logs 的数据。
"""

import io
import sys
from pathlib import Path
from xml.sax.saxutils import escape

# 让脚本能从 server/ 目录导入 app 包
SERVER_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER_DIR))

from sqlalchemy import select  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.models.camera import Camera  # noqa: E402

# 仓库根 static/ 目录（server/ 的上一级）
STATIC_DIR = SERVER_DIR.parent / "static"
THUMB_DIR = STATIC_DIR / "thumbs"


def _svg_content(code: str, name: str) -> str:
    """生成 320x180 的占位缩略图（演示用，不含真实监控画面）。"""
    c1 = escape(code)
    c2 = escape(name)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180" viewBox="0 0 320 180">'
        '<rect width="320" height="180" fill="#0f2744"/>'
        '<rect x="10" y="10" width="300" height="160" fill="none" stroke="#3d6fa8" stroke-width="2" stroke-dasharray="6 4"/>'
        f'<text x="160" y="76" text-anchor="middle" fill="#ffffff" font-size="24" font-weight="bold" font-family="Microsoft YaHei">{c1}</text>'
        f'<text x="160" y="110" text-anchor="middle" fill="#9fc0e8" font-size="13" font-family="Microsoft YaHei">{c2}</text>'
        '<text x="160" y="156" text-anchor="middle" fill="#5f7fa5" font-size="11" font-family="Microsoft YaHei">演示占位缩略图 · 非真实监控画面</text>'
        "</svg>"
    )


def seed() -> tuple[list[str], list[str]]:
    """为 thumb_path 为空的摄像头生成占位图并回填路径，返回 (新增列表, 跳过列表)。"""
    THUMB_DIR.mkdir(parents=True, exist_ok=True)
    created: list[str] = []
    skipped: list[str] = []
    with SessionLocal() as session:
        cameras = session.execute(select(Camera).order_by(Camera.id)).scalars().all()
        for camera in cameras:
            if camera.thumb_path:
                skipped.append(camera.code)
                continue
            relative = f"thumbs/{camera.code}.svg"
            target = STATIC_DIR / relative
            io.open(target, "w", encoding="utf-8", newline="\n").write(_svg_content(camera.code, camera.name))
            camera.thumb_path = relative
            created.append(camera.code)
        session.commit()
    return created, skipped


def main() -> None:
    created, skipped = seed()
    print(f"新增缩略图 {len(created)} 个：{', '.join(created) or '-'}")
    print(f"已存在跳过 {len(skipped)} 个：{', '.join(skipped) or '-'}")


if __name__ == "__main__":
    main()
