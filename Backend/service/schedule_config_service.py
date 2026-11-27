# -*- coding: utf-8 -*-
"""用户级课表显示配置：每节课起止时间、节次分组方式、显示字段。

默认作息：1~2 节 8:00-9:35，3~4 节 10:00-11:35，5~6 节 14:00-15:35，
7~8 节 16:00-17:35，9~11 节 18:30-21:00，12 节 21:05-21:35。
所有配置按 user_id 隔离，只影响课表展示与 ICS 订阅时间。
"""
import json
import re
from typing import Optional

from sqlalchemy.orm import Session

from Backend.models.schedule_config import UserScheduleConfig

SLOT_COUNT = 12
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def _default_slot_times() -> list:
    """默认作息：上午 1~4 节、下午 5~8 节、晚上 9~12 节。

    1~2 节 8:00-9:35；3~4 节 10:00-11:35；5~6 节 14:00-15:35；
    7~8 节 16:00-17:35；9~11 节 18:30-21:00；12 节 21:05-21:35。
    """
    pairs = [
        ("08:00", "08:40"), ("08:55", "09:35"),
        ("10:00", "10:40"), ("10:55", "11:35"),
        ("14:00", "14:40"), ("14:55", "15:35"),
        ("16:00", "16:40"), ("16:55", "17:35"),
        ("18:30", "19:10"), ("19:25", "20:05"), ("20:20", "21:00"),
        ("21:05", "21:35"),
    ]
    return [{"start": s, "end": e} for s, e in pairs]


def _fmt(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _mins(text: str) -> int:
    m = _TIME_RE.match(str(text or ""))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else -1


def default_config() -> dict:
    return {
        "slot_times": _default_slot_times(),
        "group_mode": "preset",
        "custom_groups": "1-2,3-4,5-6,7-8,9-11,12",
        "display": {"teacher": True, "classroom": True, "slot": True, "time": True},
    }


def _parse_groups(text: str) -> list:
    out = []
    for part in str(text or "").split(","):
        part = part.strip()
        if not part:
            continue
        pair = re.split(r"[-~,，至到]", part)
        try:
            if len(pair) == 1:
                n = int(pair[0])
                if not 1 <= n <= SLOT_COUNT:
                    return []
                out.append([n, n])
                continue
            if len(pair) != 2:
                return []
            a, b = int(pair[0]), int(pair[1])
        except ValueError:
            return []
        if not (1 <= a <= SLOT_COUNT and 1 <= b <= SLOT_COUNT and a <= b):
            return []
        out.append([a, b])
    return out


def groups_of(config: dict) -> list:
    mode = config.get("group_mode", "preset")
    if mode == "preset":
        return [[1, 2], [3, 4], [5, 6], [7, 8], [9, 11], [12, 12]]
    if mode == "custom":
        groups = _parse_groups(config.get("custom_groups"))
        if groups:
            return groups
        mode = "2"
    try:
        size = max(1, min(SLOT_COUNT, int(mode)))
    except (TypeError, ValueError):
        size = 2
    return [[a, min(SLOT_COUNT, a + size - 1)]
            for a in range(1, SLOT_COUNT + 1, size)]


def group_label(a: int, b: int, with_slot: bool = True) -> str:
    if not with_slot:
        return ""
    return f"{a}至{b}节" if b > a else f"第{b}节"


def group_time(config: dict, a: int, b: int) -> str:
    times = config.get("slot_times") or []
    if len(times) < SLOT_COUNT:
        return ""
    start = times[a - 1].get("start", "")
    end = times[b - 1].get("end", "")
    # 8:00 去掉前导零，显示更接近日常书写
    start = start.lstrip("0") or "0"
    end = end.lstrip("0") or "0"
    return f"{start}至{end}"


def course_minutes(config: dict, start_slot: int, end_slot: int):
    times = config.get("slot_times") or []
    if len(times) < SLOT_COUNT:
        return None
    s, e = _mins(times[start_slot - 1].get("start")), _mins(times[end_slot - 1].get("end"))
    if s < 0 or e < 0:
        return None
    return s, e


def get_config(db: Session, user_id: int) -> dict:
    row = db.query(UserScheduleConfig).filter(UserScheduleConfig.user_id == user_id).first()
    if not row:
        return default_config()
    try:
        slot_times = json.loads(row.slot_times or "[]")
    except Exception:
        slot_times = []
    if not isinstance(slot_times, list) or len(slot_times) != SLOT_COUNT:
        slot_times = _default_slot_times()
    try:
        display = json.loads(row.display or "{}")
    except Exception:
        display = {}
    if not isinstance(display, dict):
        display = {}
    base = default_config()["display"]
    for key, value in base.items():
        display[key] = bool(display.get(key, value))
    return {
        "slot_times": slot_times,
        "group_mode": row.group_mode or "2",
        "custom_groups": row.custom_groups or "",
        "display": display,
    }


def save_config(db: Session, user_id: int, data: dict) -> dict:
    current = get_config(db, user_id)
    times = data.get("slot_times")
    if times is None:
        times = current["slot_times"]
    if not isinstance(times, list) or len(times) != SLOT_COUNT:
        return {"ok": False, "message": "需要设置 12 节课的起止时间"}
    clean = []
    for item in times:
        if not isinstance(item, dict):
            return {"ok": False, "message": "每节课的时间格式不正确"}
        s, e = _mins(item.get("start")), _mins(item.get("end"))
        if s < 0 or e < 0 or e <= s:
            return {"ok": False, "message": "每节课结束时间必须晚于开始时间（HH:MM）"}
        clean.append({"start": _fmt(s), "end": _fmt(e)})

    mode = str(data.get("group_mode") or current["group_mode"])
    custom = str(data.get("custom_groups") or current["custom_groups"])
    if mode == "custom" and not _parse_groups(custom):
        return {"ok": False, "message": "自定义分组格式应为 1-2,3-4,5-6,7-8,9-10,11-12"}
    if mode not in ("preset", "1", "2", "3", "4", "custom"):
        return {"ok": False, "message": "分组方式不合法"}

    display = dict(current["display"])
    incoming = data.get("display") or {}
    if isinstance(incoming, dict):
        for key in display:
            if key in incoming:
                display[key] = bool(incoming[key])

    row = db.query(UserScheduleConfig).filter(UserScheduleConfig.user_id == user_id).first()
    if not row:
        row = UserScheduleConfig(user_id=user_id)
        db.add(row)
    row.slot_times = json.dumps(clean, ensure_ascii=False)
    row.group_mode = mode
    row.custom_groups = custom
    row.display = json.dumps(display, ensure_ascii=False)
    db.commit()
    return {"ok": True, "data": get_config(db, user_id)}
