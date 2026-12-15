"""生成演示用疑似事件：6 条待复核样例事件 + 占位 SVG 截图。

用法（在 server/ 目录下）：python scripts/seed_demo_events.py
幂等：事件编号固定为 AL-{当日}-9001..9006，已存在则跳过；截图写入仓库根 static/snapshots/（该目录不进 Git）。
检测服务（/api/v1/infer/events）尚未实现，本脚本仅用于事件列表/复核切片联调与演示。
"""

import io
import sys
from datetime import datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

# 让脚本能从 server/ 目录导入 app 包
SERVER_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER_DIR))

from sqlalchemy import select  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.models.camera import Camera  # noqa: E402
from app.models.detection_rule import DetectionRule  # noqa: E402
from app.models.event import Event  # noqa: E402
from app.models.model_version import ModelVersion  # noqa: E402

# 仓库根 static/ 目录（server/ 的上一级）
STATIC_DIR = SERVER_DIR.parent / "static"
SNAPSHOT_DIR = STATIC_DIR / "snapshots"

EVENT_LABELS = {
    "fire": "明火",
    "smoke": "烟雾",
    "fall": "跌倒",
    "intrusion": "禁区入侵",
    "illegal_park": "违停",
    "fire_lane": "通道占用",
}

# (摄像头编号, 事件类型, 持续秒数, 置信度)
SEED_EVENTS = [
    ("CAM-01", "fire", 12, 0.823),
    ("CAM-02", "smoke", 42, 0.871),
    ("CAM-03", "fall", 9, 0.642),
    ("CAM-02", "intrusion", 18, 0.512),
    ("CAM-06", "illegal_park", 186, 0.634),
    ("CAM-05", "fire_lane", 128, 0.588),
]


def _svg_content(camera_name: str, event_label: str, start_time: datetime) -> str:
    """生成 640x360 的占位截图（演示用，不含真实画面）。"""
    c1 = escape(camera_name)
    c2 = escape(event_label)
    c3 = escape(start_time.strftime("%Y-%m-%d %H:%M:%S"))
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360" viewBox="0 0 640 360">'
        '<rect width="640" height="360" fill="#0f2744"/>'
        '<rect x="16" y="16" width="608" height="328" fill="none" stroke="#3d6fa8" stroke-width="2" stroke-dasharray="8 6"/>'
        f'<text x="320" y="140" text-anchor="middle" fill="#ffffff" font-size="26" font-family="Microsoft YaHei">{c1}</text>'
        f'<text x="320" y="190" text-anchor="middle" fill="#ffb347" font-size="34" font-weight="bold" font-family="Microsoft YaHei">疑似「{c2}」</text>'
        f'<text x="320" y="238" text-anchor="middle" fill="#9fc0e8" font-size="16" font-family="Consolas">{c3}</text>'
        '<text x="320" y="322" text-anchor="middle" fill="#5f7fa5" font-size="13" font-family="Microsoft YaHei">CampusGuard 演示占位截图 · 非真实监控画面</text>'
        "</svg>"
    )


def seed() -> tuple[list[str], list[str]]:
    """写入样例事件与占位截图，返回 (新增事件编号列表, 跳过列表)。"""
    today = datetime.now().strftime("%Y%m%d")
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now().replace(microsecond=0)
    created: list[str] = []
    skipped: list[str] = []

    with SessionLocal() as session:
        cameras = {c.code: c for c in session.execute(select(Camera)).scalars().all()}
        existing = set(session.execute(select(Event.event_no)).scalars().all())

        for index, (camera_code, event_type, duration_sec, confidence) in enumerate(SEED_EVENTS, start=1):
            event_no = f"AL-{today}-{9000 + index}"
            if event_no in existing:
                skipped.append(event_no)
                continue
            camera = cameras.get(camera_code)
            if camera is None:
                raise SystemExit(f"缺少摄像头 {camera_code}，请先执行 docs/schema.sql")

            rule = session.execute(
                select(DetectionRule)
                .where(DetectionRule.camera_id == camera.id, DetectionRule.event_type == event_type, DetectionRule.enabled == 1)
                .order_by(DetectionRule.id)
            ).scalars().first()
            if rule is None:
                raise SystemExit(f"摄像头 {camera_code} 缺少 {event_type} 规则，请先执行 docs/schema.sql")

            model = session.execute(
                select(ModelVersion)
                .where(ModelVersion.model_type == rule.model_type, ModelVersion.is_active == 1)
                .order_by(ModelVersion.id)
            ).scalars().first()
            level = (rule.level_rules or {}).get("default", "mid")
            start_time = now - timedelta(minutes=index * 7 + 3)
            end_time = start_time + timedelta(seconds=duration_sec)
            snapshot_rel = f"snapshots/{event_no}.svg"
            svg = _svg_content(camera.name, EVENT_LABELS[event_type], start_time)
            io.open(SNAPSHOT_DIR / f"{event_no}.svg", "w", encoding="utf-8", newline="\n").write(svg)

            session.add(
                Event(
                    event_no=event_no,
                    camera_id=camera.id,
                    region_id=rule.region_id,
                    rule_id=rule.id,
                    model_version_id=model.id if model else None,
                    target_id=f"TRK-{9000 + index}" if rule.model_type == "general" else None,
                    event_type=event_type,
                    event_level=level,
                    start_time=start_time,
                    end_time=end_time,
                    duration_sec=duration_sec,
                    confidence=confidence,
                    status="pending",
                    snapshot_path=snapshot_rel,
                )
            )
            created.append(event_no)
        session.commit()
    return created, skipped


def main() -> None:
    created, skipped = seed()
    print(f"新增事件 {len(created)} 条：{', '.join(created) or '-'}")
    print(f"已存在跳过 {len(skipped)} 条：{', '.join(skipped) or '-'}")
    print(f"占位截图目录：{SNAPSHOT_DIR}")


if __name__ == "__main__":
    main()
