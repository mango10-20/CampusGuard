"""vision/rules.py 单元测试（不依赖模型/视频/网络）。

运行：
    D:\\software\\Anaconda3\\envs\\torch241_cu124\\python.exe vision\\tools\\test_rules.py
"""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rules import (  # noqa: E402
    Detection, RuleEngine, ACTIVE_BOX_IOU, active_event_boxes, apply_task_region_snapshot,
    level_for, match_active_box, regions_from_task,
)

TZ = timezone(timedelta(hours=8))
BASE_DT = datetime(2026, 12, 16, 12, 0, 0, tzinfo=TZ)
passed = 0
failed = 0


def check(name, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"PASS {name}")
    else:
        failed += 1
        print(f"FAIL {name} {extra}")


def rule(rule_id, cam, event, model, classes, *, threshold=0.4, confirm=0, min_dur=3, max_gap=3,
         stationary=0, cooldown=60, region=None, level="mid", active_start=None, active_end=None):
    return {
        "id": rule_id, "cameraCode": cam, "regionId": region, "eventType": event, "modelType": model,
        "classNames": classes, "confThreshold": threshold, "confirmFrames": confirm,
        "minDurationSec": min_dur, "maxGapFrames": max_gap, "stationaryThresholdPx": stationary,
        "cooldownSec": cooldown, "activeStart": active_start, "activeEnd": active_end,
        "levelRules": {"default": level}, "enabled": True,
    }


def camera(code):
    return {"code": code, "enabled": True, "source": "", "detect": "", "fps": 5}


def engine_for(rules, regions=None):
    cams = sorted({r["cameraCode"] for r in rules})
    cfg = {"cameras": [camera(c) for c in cams], "regions": regions or [], "rules": rules}
    return RuleEngine(cfg)


def feed(eng, cam, t, general=None, special=None, base_dt=BASE_DT):
    now_dt = base_dt + timedelta(seconds=t)
    return eng.process_frame(cam, t, now_dt, t, {"general": general or [], "special": special or []})


def det_inside(idx=0):
    # CAM-02 区域 1（实验室核心操作区）内的静止人员框：底边中心约 (420, 337)
    return Detection("person", 0.9, (340.0, 120.0, 500.0, 337.0))


def bus_det(dx=0.0, dy=0.0):
    # CAM-06 区域 3 内的公交车框：底边中心约 (430, 310)
    return Detection("bus", 0.9, (350.0 + dx, 200.0 + dy, 510.0 + dx, 310.0 + dy))


# ---------- 1. 连续帧类：确认帧 + 最短持续 ----------
r_fire = rule(1, "CAM-01", "fire", "special", ["fire", "flame"], threshold=0.35, confirm=3, min_dur=2, max_gap=3)
eng = engine_for([r_fire])
fire_box = (200.0, 100.0, 360.0, 260.0)
fire_det = Detection("fire", 0.8, fire_box)
events = []
for i in range(10):  # t=0..1.8 共 10 帧，不足 2s
    events += feed(eng, "CAM-01", round(i * 0.2, 3), special=[fire_det])
check("pre: 1.8s 未满最短持续不开启", len([e for e in events if e.state == "open"]) == 0, str(events))
for i in range(10, 16):  # t=2.0 起达到 2s
    events += feed(eng, "CAM-01", round(i * 0.2, 3), special=[fire_det])
opens = [e for e in events if e.state == "open"]
check("pre: 达到确认帧与 2s 开启且 targetId 固定场景级", len(opens) == 1 and opens[0].target_id == "B0-FULL" and opens[0].event_key == "CAM-01|1|fire|B0-FULL", str(opens))
check("pre: open 时长约 2s 且事件从首帧开始", opens and opens[0].duration_sec == 2 and opens[0].start_dt <= BASE_DT, str(opens[0] if opens else ""))

# 中断 <= max_gap 容忍；超过才关闭
eng2 = engine_for([r_fire])
ev2 = []
for i in range(11):  # 0..2.0 开启
    ev2 += feed(eng2, "CAM-01", round(i * 0.2, 3), special=[fire_det])
check("pre-gap: 先开启事件", len([e for e in ev2 if e.state == "open"]) == 1)
for k in range(3):  # 缺 3 帧（=max_gap）
    ev2 += feed(eng2, "CAM-01", round((11 + k) * 0.2, 3), special=[])
check("pre-gap: 缺 <=3 帧保持活跃不关闭", len([e for e in ev2 if e.state == "close"]) == 0, str([e.state for e in ev2]))
ev2 += feed(eng2, "CAM-01", round(14 * 0.2, 3), special=[fire_det])  # 命中恢复
for k in range(3):
    ev2 += feed(eng2, "CAM-01", round((15 + k) * 0.2, 3), special=[])
check("pre-gap: 恢复后缺 3 帧仍不关闭", len([e for e in ev2 if e.state == "close"]) == 0)
ev2 += feed(eng2, "CAM-01", round(18 * 0.2, 3), special=[])  # 第 4 帧缺失 > max_gap
closes = [e for e in ev2 if e.state == "close"]
check("pre-gap: 缺 >max_gap 帧关闭事件", len(closes) == 1 and closes[0].event_key == opens[0].event_key and closes[0].duration_sec == 2, str(closes))

# 未达 confirm/min 且中断超限 -> 重置后需重新累计
eng3 = engine_for([r_fire])
ev3 = []
for i in range(2):  # 只命中 2 帧 < confirm 3
    ev3 += feed(eng3, "CAM-01", round(i * 0.2, 3), special=[fire_det])
for i in range(2, 6):  # 缺 4 帧 > max_gap 3 -> 候选重置
    ev3 += feed(eng3, "CAM-01", round(i * 0.2, 3), special=[])
for i in range(6, 11):  # 再命中 5 帧 (1s) 不足 min2s
    ev3 += feed(eng3, "CAM-01", round(i * 0.2, 3), special=[fire_det])
for i in range(11, 16):  # t=2.2..3.0，累计 1.8s 仍不足 2s
    ev3 += feed(eng3, "CAM-01", round(i * 0.2, 3), special=[fire_det])
check("pre-reset: 中断超限后重新累计、不足 2s 不开启", len([e for e in ev3 if e.state == "open"]) == 0)
for i in range(16, 17):  # t=3.2 累计 2.0s 开启
    ev3 += feed(eng3, "CAM-01", round(i * 0.2, 3), special=[fire_det])
check("pre-reset: 重新累计满 2s 后开启一次", len([e for e in ev3 if e.state == "open"]) == 1, str([e.state for e in ev3]))

# ---------- 1b. 现象类场景级单计数器（跨 32px 边界抖动 / 同帧多框） ----------
# 中心 x 在 398 与 402 之间交替（旧 32px 网格分别为 qx=12 与 qx=13），应只开一条 targetId=B0-FULL 的事件
r_jitter = rule(1, "CAM-01", "fire", "special", ["fire"], confirm=2, min_dur=0.2, max_gap=1, cooldown=0)
eng_j = engine_for([r_jitter])
jitter_a = Detection("fire", 0.8, (348.0, 100.0, 448.0, 200.0))  # 中心 (398, 150) -> 旧 qx=12
jitter_b = Detection("fire", 0.8, (352.0, 100.0, 452.0, 200.0))  # 中心 (402, 150) -> 旧 qx=13
ev_j = []
for i in range(8):  # t=0..1.4，逐帧在网格边界两侧交替
    ev_j += feed(eng_j, "CAM-01", round(i * 0.2, 3), special=[jitter_b if i % 2 else jitter_a])
j_opens = [e for e in ev_j if e.state == "open"]
check(
    "scene-jitter: 中心框抖动跨 32px 边界仍只开一条事件且 targetId 恒为 B0-FULL",
    len(j_opens) == 1 and all(e.target_id == "B0-FULL" and e.event_key == "CAM-01|1|fire|B0-FULL" for e in ev_j),
    str([(e.state, e.target_id, e.event_key) for e in ev_j]),
)

# 同帧多个达标框：取最高 conf（0.9）参与计数与上报；另一处低 conf 达标框（0.5）不另开事件；阈值下检测不算命中
r_multi = rule(1, "CAM-01", "fire", "special", ["fire"], threshold=0.4, confirm=3, min_dur=0.4, max_gap=1, cooldown=0)
eng_m = engine_for([r_multi])
high_det = Detection("fire", 0.9, (200.0, 100.0, 360.0, 260.0))
low_det = Detection("fire", 0.5, (500.0, 100.0, 660.0, 260.0))  # 另一位置、仍 >= 阈值
below_det = Detection("fire", 0.35, (650.0, 300.0, 750.0, 400.0))  # < 阈值，不算命中
ev_m = []
for i in range(9):  # t=0..1.6，每帧两个达标框（t=1.4 产生 update）
    ev_m += feed(eng_m, "CAM-01", round(i * 0.2, 3), special=[high_det, low_det, below_det])
m_opens = [e for e in ev_m if e.state == "open"]
m_updates = [e for e in ev_m if e.state == "update"]
check(
    "scene-multibox: 同帧多达标框取最高 conf、低 conf 不影响计数",
    len(m_opens) == 1 and m_opens[0].confidence == 0.9 and len(m_updates) >= 1
    and all(e.target_id == "B0-FULL" for e in ev_m) and all(e.confidence == 0.9 for e in m_updates),
    str([(e.state, e.target_id, e.confidence) for e in ev_m]),
)

# ---------- 2. 冷却 ----------
r_fire_cool = rule(1, "CAM-01", "fire", "special", ["fire"], confirm=3, min_dur=2, max_gap=1, cooldown=10)
eng4 = engine_for([r_fire_cool])
ev4 = []
for i in range(11):  # 1.0 开启 (t=2.0)
    ev4 += feed(eng4, "CAM-01", round(i * 0.2, 3), special=[fire_det])
ev4 += feed(eng4, "CAM-01", 2.2, special=[])  # gap1
ev4 += feed(eng4, "CAM-01", 2.4, special=[])  # gap2>1 -> close at 2.4
closes4 = [e for e in ev4 if e.state == "close"]
check("cooldown: 先 closes 一次", len([e for e in ev4 if e.state == "open"]) == 1 and len(closes4) == 1, str([e.state for e in ev4]))
# 从 t=3.0 起连续命中同一位置；冷却到 12.4 才满 10s（2.4+10）
opens5, closes5 = [], []
for i in range(15, 63):  # t=3.0 .. 12.4
    t = round(i * 0.2, 3)
    for e in feed(eng4, "CAM-01", t, special=[fire_det]):
        if e.state == "open":
            opens5.append((t, e))
        if e.state == "close":
            closes5.append((t, e))
check("cooldown: 冷却期内不开启", all(t >= 12.4 - 1e-6 for t, _ in opens5) and len(opens5) == 1, f"opens={[(t) for t,_ in opens5]}")

# ---------- 3. 等级升级 + 时段 ----------
check("level: fall mid 5s(>2*2) 升 high", level_for({"levelRules": {"default": "mid"}, "minDurationSec": 2}, 5) == "high")
check("level: fire high 不继续升", level_for({"levelRules": {"default": "high"}, "minDurationSec": 2}, 99) == "high")
check("level: 缺省等级 mid 且未超 2 倍保持", level_for({"levelRules": {}, "minDurationSec": 2}, 4) == "mid")
r_fall = rule(12, "CAM-03", "fall", "special", ["fall"], confirm=1, min_dur=2, max_gap=5, cooldown=0, level="mid")
eng_lv = engine_for([r_fall])
fall_box = Detection("fall", 0.9, (300.0, 300.0, 400.0, 420.0))
lv_events = []
for i in range(31):  # t=0..6.0
    lv_events += feed(eng_lv, "CAM-03", round(i * 0.2, 3), special=[fall_box])
lv_open = [e for e in lv_events if e.state == "open"]
lv_updates = [e for e in lv_events if e.state == "update"]
check("level-engine: 开启时 mid，持续 >4s 更新为 high", lv_open and lv_open[0].event_level == "mid" and any(e.event_level == "high" for e in lv_updates) and len(lv_updates) >= 2, f"open={[e.event_level for e in lv_open]} upd={[(e.duration_sec,e.event_level) for e in lv_updates]}")

r_window = rule(13, "CAM-04", "fall", "special", ["fall"], confirm=1, min_dur=1, max_gap=5, active_start="08:00", active_end="09:00")
eng_w = engine_for([r_window])
window_box = Detection("fall", 0.9, (300.0, 300.0, 400.0, 420.0))
outside = []
for i in range(10):
    outside += feed(eng_w, "CAM-04", round(i * 0.2, 3), special=[window_box], base_dt=datetime(2026, 12, 16, 12, 0, 0, tzinfo=TZ))
check("window: 12:00 不在 08:00-09:00 不判定", len(outside) == 0, str([e.state for e in outside]))
inside = []
for i in range(10):
    inside += feed(eng_w, "CAM-04", round(i * 0.2, 3), special=[window_box], base_dt=datetime(2026, 12, 16, 8, 30, 0, tzinfo=TZ))
check("window: 08:30 在时段内正常开启", len([e for e in inside if e.state == "open"]) == 1)

# ---------- 4. 禁区入侵（跟踪 + 区域 + 最短停留 + 迟滞） ----------
region1 = {"id": 1, "cameraCode": "CAM-02", "points": [[0.38, 0.30], [0.72, 0.28], [0.78, 0.76], [0.34, 0.78]], "bufferPx": 8, "enabled": True}
r_intrusion = rule(14, "CAM-02", "intrusion", "general", ["person"], threshold=0.45, confirm=0, min_dur=3, max_gap=5, cooldown=120, region=1, level="high")
eng_i = engine_for([r_intrusion], [region1])
ev_i = []
for i in range(13):  # t=0..2.4 停留不足 3s
    ev_i += feed(eng_i, "CAM-02", round(i * 0.2, 3), general=[det_inside()])
check("intrusion: 停留 2.4s 不开启", len([e for e in ev_i if e.state == "open"]) == 0)
for i in range(13, 20):  # t=2.6..3.8
    ev_i += feed(eng_i, "CAM-02", round(i * 0.2, 3), general=[det_inside()])
i_open = [e for e in ev_i if e.state == "open"]
check("intrusion: 停留满 3s 开启且 TRK 编号", len(i_open) == 1 and i_open[0].target_id == "TRK-0001" and i_open[0].event_key == "CAM-02|14|intrusion|TRK-0001", str(i_open))
for i in range(20, 30):  # 缺失 10 帧 > max_gap 5 -> 关闭
    ev_i += feed(eng_i, "CAM-02", round(i * 0.2, 3), general=[])
i_close = [e for e in ev_i if e.state == "close"]
check("intrusion: 丢失 >5 帧关闭且时长 >=3s", len(i_close) == 1 and i_close[0].duration_sec == 3, str(i_close and (i_close[0].duration_sec, i_close[0].event_key)))

# 短暂穿行
eng_brief = engine_for([r_intrusion], [region1])
ev_brief = []
for i in range(14):  # 0..2.6s <3s
    ev_brief += feed(eng_brief, "CAM-02", round(i * 0.2, 3), general=[det_inside()])
for i in range(14, 25):
    ev_brief += feed(eng_brief, "CAM-02", round(i * 0.2, 3), general=[])
check("intrusion: 短暂穿行 <3s 不开启", len([e for e in ev_brief if e.state == "open"]) == 0)

# 迟滞：用整幅矩形区域直接测试 _region_hit_state
eng_h = engine_for([r_intrusion], [{"id": 9, "cameraCode": "CAM-02", "points": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]], "bufferPx": 10, "enabled": True}])
reg_h = eng_h.regions[9]
left_edge_x = 0.1 * 854  # 85.4
check("hysteresis: 区外边缘内缩带 stay_out 不进入", eng_h._region_hit_state(reg_h, (left_edge_x + 3, 240.0), False) == "stay_out")
check("hysteresis: 距边 >=buffer 才 enter", eng_h._region_hit_state(reg_h, (left_edge_x + 12, 240.0), False) == "enter")
check("hysteresis: 已在区内边缘带 stay 不退出", eng_h._region_hit_state(reg_h, (left_edge_x - 3, 240.0), True) == "stay")
check("hysteresis: 越出外扩 buffer 才 exit", eng_h._region_hit_state(reg_h, (left_edge_x - 12, 240.0), True) == "exit")

# ---------- 5. 违停/消防通道：车辆静止判定 ----------
region3 = {"id": 3, "cameraCode": "CAM-06", "points": [[0.18, 0.48], [0.86, 0.46], [0.90, 0.82], [0.14, 0.84]], "bufferPx": 10, "enabled": True}
r_park = rule(15, "CAM-06", "illegal_park", "general", ["car", "truck", "bus"], threshold=0.5, confirm=0, min_dur=2, max_gap=15, stationary=15, cooldown=300, region=3, level="mid")
eng_p = engine_for([r_park], [region3])
ev_p = []
# 前 10 帧每次右移 4px（累计移动），之后 5 帧保持静止
for i in range(10):
    ev_p += feed(eng_p, "CAM-06", round(i * 0.2, 3), general=[bus_det(dx=i * 4.0)])
check("illegal_park: 区域内移动（位移>=15px）不开启", len([e for e in ev_p if e.state == "open"]) == 0)
for i in range(10, 15):  # 5 帧静止（位置偏移 36px 保持）
    ev_p += feed(eng_p, "CAM-06", round(i * 0.2, 3), general=[bus_det(dx=36.0)])
p_open = [e for e in ev_p if e.state == "open"]
check("illegal_park: 最近 5 帧静止后开启", len(p_open) == 1 and p_open[0].event_key.endswith("|TRK-0001"), str([e.state for e in ev_p]))
# 继续静止更新、最后离开区域 -> close
for i in range(15, 25):
    ev_p += feed(eng_p, "CAM-06", round(i * 0.2, 3), general=[bus_det(dx=36.0)])
p_upd = [e for e in ev_p if e.state == "update"]
check("illegal_park: 持续中存在 update 且等级 mid", len(p_upd) >= 1 and p_upd[-1].event_level == "mid")
# 逐步移出区域右侧（每帧 +50px 保持 IoU>=0.3 由同一 TRK 跟踪，最终底边中心越出外扩多边形）
for step, dx in enumerate([86.0, 136.0, 186.0, 236.0, 286.0, 336.0, 386.0]):
    ev_p += feed(eng_p, "CAM-06", round((25 + step) * 0.2, 3), general=[bus_det(dx=dx)])
p_close = [e for e in ev_p if e.state == "close"]
check("illegal_park: 离开区域立即 close", len(p_close) == 1 and p_close[0].event_key == p_open[0].event_key, str([e.event_key for e in p_close]))

# ---------- 6. 关闭后同 key 可再开（冷却 0，presence 与 tracking 各一例） ----------
r_fire0 = rule(1, "CAM-01", "fire", "special", ["fire"], confirm=2, min_dur=1, max_gap=1, cooldown=0)
eng_re = engine_for([r_fire0])
re_opens = []
for i in range(6):  # t=0..1.0 -> open at 1.0
    re_opens += feed(eng_re, "CAM-01", round(i * 0.2, 3), special=[fire_det])
re_opens += feed(eng_re, "CAM-01", 1.2, special=[])
re_opens += feed(eng_re, "CAM-01", 1.4, special=[])  # gap2>1 -> close
for i in range(8, 16):  # t=1.6..3.0 同位置再次命中满 1s -> 再开
    re_opens += feed(eng_re, "CAM-01", round(i * 0.2, 3), special=[fire_det])
ro = [e for e in re_opens if e.state == "open"]
check("reopen-presence: 关闭后同 key 再次开启", len(ro) == 2 and ro[0].event_key == ro[1].event_key, str([(e.state, e.event_key, e.duration_sec) for e in re_opens]))

r_intr0 = rule(14, "CAM-02", "intrusion", "general", ["person"], threshold=0.45, confirm=0, min_dur=1, max_gap=2, cooldown=0, region=1)
eng_rt = engine_for([r_intr0], [region1])
rt = []
for i in range(6):  # t=0..1.0 open
    rt += feed(eng_rt, "CAM-02", round(i * 0.2, 3), general=[det_inside()])
# 连续缺失 3 帧 > max_gap 2 触发 close（track 保留），再回到区域同位置满 1s 再次开启
for i in range(6, 9):  # t=1.2,1.4,1.6 无检测 -> 第 3 帧缺失关闭
    rt += feed(eng_rt, "CAM-02", round(i * 0.2, 3), general=[])
for i in range(9, 15):  # t=1.8..2.8 满 1s 再开
    rt += feed(eng_rt, "CAM-02", round(i * 0.2, 3), general=[det_inside()])
rto = [e for e in rt if e.state == "open"]
rtc = [e for e in rt if e.state == "close"]
check("reopen-tracking: 离开关闭后可再次开启", len(rto) == 2 and len(rtc) >= 1, str([(e.state, e.target_id) for e in rt]))

# ---------- 7. 结束时关闭活跃事件 ----------
eng_fin = engine_for([r_fire])
ev_fin = []
for i in range(11):  # open at t=1.0? min_dur=2 -> open at 2.0
    ev_fin += feed(eng_fin, "CAM-01", round(i * 0.2, 3), special=[fire_det])
fin = eng_fin.finish_camera("CAM-01", 2.2, BASE_DT + timedelta(seconds=2.2), 2.2)
check("finish: EOF 时关闭活跃事件", len([e for e in ev_fin if e.state == "open"]) == 1 and len(fin) == 1 and fin[0].state == "close", str(fin))

# ---------- 8. 任务区域快照：替换本地配置、区域外目标不报、无绑定规则跳过 ----------
# 任务下发的区域 2：纵向梯形（近处禁停区），与本地 config.yaml 的旧横向宽梯形不同
snap_region = {"id": 2, "cameraCode": "CAM-05", "points": [[0.25, 0.98], [0.44, 0.11], [0.51, 0.12], [0.72, 0.98]], "bufferPx": 10, "enabled": True}
local_region = {"id": 2, "cameraCode": "CAM-05", "points": [[0.10, 0.55], [0.92, 0.52], [0.94, 0.88], [0.08, 0.90]], "bufferPx": 8, "enabled": True}
merged = regions_from_task([snap_region], [local_region])
check("task-region: 带 regions 时整体替换本地区域", len(merged) == 1 and merged[0]["points"] == snap_region["points"], str(merged))
check("task-region: 无 regions 时沿用本地区域", regions_from_task(None, [local_region])[0]["points"] == local_region["points"])

# 近处车（底边中心约 440,342）在禁停区内；远处车（约 503,109）在区域外
near_car = Detection("car", 0.82, (360.0, 220.0, 520.0, 342.0))
far_car = Detection("car", 0.78, (470.0, 60.0, 536.0, 109.0))
r_fire_lane = rule(16, "CAM-05", "fire_lane", "general", ["car", "truck", "bus"],
                   threshold=0.6, confirm=0, min_dur=1, max_gap=15, stationary=10,
                   cooldown=300, region=2, level="mid")
kept = apply_task_region_snapshot([r_fire_lane], [snap_region])
check("task-region: 绑定区域的占用规则保留", len(kept) == 1)
eng_task = engine_for(kept, merged)
ev_task = []
for i in range(12):  # t=0..2.2，近处车静止满 1s
    ev_task += feed(eng_task, "CAM-05", round(i * 0.2, 3), general=[near_car, far_car])
task_opens = [e for e in ev_task if e.state == "open"]
check("task-region: 区域内车触发、区域外车不触发（只 1 条）",
      len(task_opens) == 1 and task_opens[0].target_id.startswith("TRK-"), str([(e.target_id, e.event_key) for e in task_opens]))

# 无 regionId / 区域不在快照中：占用规则被剔除，其余规则不受影响
r_no_region = rule(17, "CAM-05", "fire_lane", "general", ["car"], confirm=0, region=None)
r_missing_region = rule(18, "CAM-05", "illegal_park", "general", ["car"], confirm=0, region=99)
r_fire_keep = rule(19, "CAM-05", "fire", "special", ["fire"], confirm=2, min_dur=1, region=None)
filtered = apply_task_region_snapshot([r_no_region, r_missing_region, r_fire_keep], [snap_region])
check("task-region: 无 regionId 与区域不在快照中的占用规则被跳过",
      len(filtered) == 1 and filtered[0]["id"] == 19, str([r["id"] for r in filtered]))
eng_skip = engine_for(filtered, merged)
ev_skip = []
for i in range(12):
    ev_skip += feed(eng_skip, "CAM-05", round(i * 0.2, 3), general=[near_car, far_car], special=[fire_det])
check("task-region: 跳过的规则不产生事件、其余规则正常",
      len([e for e in ev_skip if e.state == "open"]) == 1 and
      [e for e in ev_skip if e.state == "open"][0].event_key.startswith("CAM-05|19|"),
      str([e.event_key for e in ev_skip if e.state == "open"]))
check("task-region: 旧任务无 regions 时不过滤占用规则",
      len(apply_task_region_snapshot([r_no_region, r_missing_region], None)) == 2)

# ---------- 9. 演示窗口红框着色：活跃事件框查询与匹配 ----------
# eng_task 此时有 1 条活跃的 fire_lane 事件（近处车），远处车未触发
active_boxes = active_event_boxes(eng_task, "CAM-05")
check("redbox: 活跃跟踪类事件框被返回且为跟踪类事件类型",
      len(active_boxes) == 1 and active_boxes[0][1] == "fire_lane", str(active_boxes))
check("redbox: 返回的框是近处车当前框（与检测框重合）",
      len(active_boxes) == 1 and abs(active_boxes[0][0][2] - near_car.bbox[2]) < 1e-6,
      str(active_boxes))
# 连续帧类事件（fire）属场景级，不应出现在跟踪类活跃框里
eng_presence = engine_for([r_fire])
for i in range(11):
    feed(eng_presence, "CAM-01", round(i * 0.2, 3), special=[fire_det])
check("redbox: 连续帧类事件不进入活跃目标框",
      len(active_event_boxes(eng_presence, "CAM-01")) == 0,
      str(active_event_boxes(eng_presence, "CAM-01")))
# 匹配：命中 / 不命中 / 小幅抖动仍命中 / 无活跃框
check("redbox: 命中活跃框返回事件类型",
      match_active_box(near_car.bbox, active_boxes) == "fire_lane")
check("redbox: 远处车框不匹配活跃框",
      match_active_box(far_car.bbox, active_boxes) is None)
jitter_box = (near_car.bbox[0] + 1, near_car.bbox[1] + 1, near_car.bbox[2] - 1, near_car.bbox[3] - 1)
check("redbox: 小幅抖动仍命中（IoU 阈值留容差）",
      match_active_box(jitter_box, active_boxes) == "fire_lane" and ACTIVE_BOX_IOU >= 0.9)
check("redbox: 无活跃框时不匹配",
      match_active_box(near_car.bbox, []) is None)
check("redbox: 匹配为纯函数不改动入参",
      active_boxes[0][0] == near_car.bbox and len(active_boxes) == 1)

print(f"\nTOTAL {passed} passed, {failed} failed")
sys.exit(0 if failed == 0 else 1)
