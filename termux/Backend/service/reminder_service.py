
import json
import re
from datetime import datetime, timedelta
from typing import List, Optional

from sqlalchemy.orm import Session

from AI import model_router
from AI.model_router import NoModelError   # 模型全挂的降级分支要用，漏 import 会 NameError（同款跟头，绝不再栽 (＞﹏＜)）
from Backend.database import SessionLocal
from Backend.models.reminder import Reminder
from Backend.service.schedule_service import WEEK_CN

DUE_WINDOW_MIN = 30  

def _to_dict(r: Reminder) -> dict:
    return {
        "id": r.id,
        "reminder_type": r.reminder_type,
        "reminder_time": r.reminder_time or "",
        "is_done": r.is_done,
    }

def _list(db: Session, user_id: int) -> List[Reminder]:
    return db.query(Reminder).filter(Reminder.user_id == user_id).order_by(Reminder.reminder_time).all()

def _check_time(value: str) -> bool:
    value = (value or "").strip()
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", value)
    if m:
        hour, minute = int(m.group(1)), int(m.group(2))
        return 0 <= hour <= 23 and 0 <= minute <= 59
    if re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{1,2}:\d{2}", value):
        try:
            datetime.strptime(value, "%Y-%m-%d %H:%M")
            return True
        except ValueError:
            return False
    return False

def set_reminder(db: Session, user_id: int, req) -> dict:
    text = (req.reminder_type or "").strip()
    time_str = (req.reminder_time or "").strip()
    if not text:
        return {"ok": False,"code": 20, "message": "提醒内容不能为空哦 (。•́︿•̀。) 提醒我提醒什么呢？"}
    if time_str and not _check_time(time_str):
        return {"ok": False,"code": 21, "message": "时间格式不对哦 (๑•́ ₃ •̀๑) 应为 HH:MM 或 YYYY-MM-DD HH:MM"}
    r = Reminder(user_id=user_id, reminder_type=text, reminder_time=time_str)
    db.add(r)
    db.commit()
    db.refresh(r)
    return {"ok": True, "data": _to_dict(r)}

def get_reminders(db: Session, user_id: int) -> dict:
    return {"ok": True, "data": {"reminders": [_to_dict(r) for r in _list(db, user_id)]}}

def update_reminder(db: Session, user_id: int, reminder_id: int, req) -> dict:
    r = db.query(Reminder).filter(Reminder.id == reminder_id, Reminder.user_id == user_id).first()
    if not r:
        return {"ok": False,"code": 22, "message": "提醒不存在，或者它不是你的哦 (´•̥ω•̥`)"}
    if req.reminder_type is not None:
        text = req.reminder_type.strip()
        if not text:
            return {"ok": False,"code": 23, "message": "提醒内容不能为空哦 (。•́︿•̀。) 提醒我提醒什么呢？"}
        r.reminder_type = text
    if req.reminder_time is not None:
        time_str = req.reminder_time.strip()
        if time_str and not _check_time(time_str):
            return {"ok": False,"code": 24, "message": "时间格式不对哦 (๑•́ ₃ •̀๑) 应为 HH:MM 或 YYYY-MM-DD HH:MM"}
        r.reminder_time = time_str
    db.commit()
    db.refresh(r)
    return {"ok": True, "data": _to_dict(r)}

def delete_reminder(db: Session, user_id: int, reminder_id: int) -> dict:
    r = db.query(Reminder).filter(Reminder.id == reminder_id, Reminder.user_id == user_id).first()
    if not r:
        return {"ok": False,"code": 25, "message": "提醒不存在，或者它不是你的哦 (´•̥ω•̥`)"}
    db.delete(r)
    db.commit()
    return {"ok": True, "data": {"id": reminder_id}}

def mark_done(db: Session, user_id: int, reminder_id: int, done: int) -> dict:
    r = db.query(Reminder).filter(Reminder.id == reminder_id, Reminder.user_id == user_id).first()
    if not r:
        return {"ok": False,"code": 25, "message": "提醒不存在，或者它不是你的哦 (´•̥ω•̥`)"}
    r.is_done = done
    db.commit()
    return {"ok": True, "data": _to_dict(r)}

def _at(now: datetime, time_str: str) -> Optional[datetime]:
    try:
        if ":" not in time_str:
            return None
        if len(time_str) > 5:
            return datetime.strptime(time_str, "%Y-%m-%d %H:%M")
        h, m = time_str.split(":")
        return now.replace(hour=int(h), minute=int(m), second=0, microsecond=0)
    except (ValueError, TypeError):
        return None

def due_list(db: Session, user_id: int) -> dict:
    now = datetime.now()
    out = []
    for r in _list(db, user_id):
        if r.is_done:
            continue
        at = _at(now, r.reminder_time or "")
        if at and at <= now <= at + timedelta(minutes=DUE_WINDOW_MIN):
            out.append(_to_dict(r))
    return {"ok": True, "data": out}

REMIND_PROMPT = """你是提醒字段抽取器。把用户话术解析成一个 JSON 对象。
只输出 JSON 本身，禁止代码块、禁止解释、禁止多余文字。

输入：
- 当前日期：YYYY-MM-DD（星期X）
- 当前时刻：HH:MM
- 用户话术：一句话

输出 JSON 字段：
- "reminder_type"：提醒内容，字符串，必填。提炼成简洁一句，如"交高数作业"。
- "reminder_time"：提醒时间，字符串，必填。只允许两种格式：HH:MM 或 YYYY-MM-DD HH:MM，禁止自然语言。

时间规则：
1. 只说钟点或"今天X点" → 输出 "HH:MM"（24小时制）。
2. 若该钟点已在当前时刻之前 → 顺延到明天，输出 "YYYY-MM-DD HH:MM"。
3. "明天/后天/X天后/下周一" → 按当前日期推算，输出 "YYYY-MM-DD HH:MM"。
4. "N分钟后/X小时后/过X分钟/半小时后/一刻钟后" → 以当前时刻为基准推算，输出 "YYYY-MM-DD HH:MM"；不足 1 分钟按 1 分钟，秒数需向上取整到下一分钟，跨天按实际日期。
5. "上午/下午/晚上/中午/凌晨"按 12 小时制换算：上午=0~11，中午=12，下午/晚上=12~23，凌晨=0~5。例：下午3点半=15:30，晚上8点=20:00。
6. "X月X日/M月D日" → 补全年份，输出 "YYYY-MM-DD HH:MM"；若该日期已早于当前日期，按明年处理。
7. 用户明确给出日期（今天除外）时，必须输出 "YYYY-MM-DD HH:MM"。
8. "暂不支持重复提醒"：每周/每天/每月/循环提醒等重复规则无法处理，输出 error 并说明需要具体日期时间。
9. 用户话术包含多个事项或多个时间时，输出 error 并要求用户拆分，不要自行选择其中一个。
10. 无法确定具体时间时输出 error，不要猜测。

内容规则：
- reminder_type 只保留要做的具体事情。
- 不要包含"提醒我/叫我/帮我/记得/到点/一会儿"等触发词和语气词。
- 不要包含时间表达式；时间只放进 reminder_time。
- 内容为空时输出 error，说明缺少提醒内容。

缺少字段时输出：{"error": "缺少什么就直说缺什么"}
示例1：
当前时刻：2026-10-24 23:30
用户话术：明早8点提醒我交高数作业
输出：{"reminder_type": "交高数作业", "reminder_time": "2026-10-25 08:00"}
示例2：
当前时刻：2026-10-24 23:30
用户话术：30秒后提醒我做下一版
输出：{"reminder_type": "做下一版", "reminder_time": "2026-10-24 23:31"}
示例3：
当前时刻：2026-10-24 16:35
用户话术：今天12:24叫我学数学
输出：{"reminder_type": "学数学", "reminder_time": "2026-10-25 12:24"}
示例4：
当前时刻：2026-11-27 10:00
用户话术：下午3点半提醒我取快递
输出：{"reminder_type": "取快递", "reminder_time": "2026-11-27 15:30"}
示例5：
当前时刻：2026-11-27 10:00
用户话术：每周一提醒我开会
输出：{"error": "暂不支持重复提醒，请给出具体日期时间"}"""

def _parse_json(text: str) -> dict:

    s = text.strip()
    if s.startswith("```"):
        s = s.strip("`")
        if s.startswith("json"):
            s = s[4:]
        s = s.strip()
    l, r = s.find("{"), s.rfind("}")
    if l == -1 or r <= l:
        return {}
    try:
        obj = json.loads(s[l:r + 1])
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}

def set_tool(utterance: str, user_id: int, **_) -> dict:
    now = datetime.now()
    messages = [
        {"role": "system", "content": REMIND_PROMPT},
        {"role": "user", "content":
            f"当前日期：{now.strftime('%Y-%m-%d')}（{WEEK_CN[now.isoweekday()]}），当前时刻：{now.strftime('%H:%M')}。用户话术：{utterance}"},
    ]
    try:
        msg, provider = model_router.chat("reasoning", messages)
        text = (msg or {}).get("content") or ""
    except NoModelError:
        text, provider = None, ""
    if not text:
        return {"ok": False,"code": 12, "error": "抽取模型暂时打瞌睡了 (´・ω・`) 请稍后重试，或走 POST /reminder/set 手动添加"}
    data = _parse_json(text)
    if not data:
        return {"ok": False,"code": 13, "error": "没听懂要提醒什么 (´･ω･`)", "hint": "追问用户：提醒什么、几点"}
    if "error" in data:
        return {"ok": False,"code": 14, "error": str(data["error"]), "hint": "信息不全，向用户追问后再调用本工具"}
    time_str = str(data.get("reminder_time") or "").strip()
    if not time_str or not _check_time(time_str):
        return {"ok": False,"code": 18, "error": f"时间格式无法识别：{time_str or '空'} (。•́︿•̀。) 试试 HH:MM 或 YYYY-MM-DD HH:MM"}
    req = type("Req", (), {"reminder_type": str(data.get("reminder_type") or ""),
                           "reminder_time": time_str})()
    with SessionLocal() as db:
        result = set_reminder(db, user_id, req)
        # 顺带生成日历导出链接（AI 回答里原样给出，用户点击即下载 .ics 导入系统日历）
        ics_url = ""
        from Backend.models.user import User
        user = db.query(User).filter(User.id == user_id).first()
        if user:
            from Backend.service import ics_service
            ics_url = ics_service.reminder_ics_url(user, result["data"]["id"])
    if not result["ok"]:
        return {"ok": False,"code": 19, "error": result["message"]}
    return {"ok": True, "reminder": result["data"], "extracted_by": provider, "ics_url": ics_url}

def query_tool(utterance: str, user_id: int, **_) -> dict:
    with SessionLocal() as db:
        reminders = [_to_dict(r) for r in _list(db, user_id)]
    pending = [r for r in reminders if not r["is_done"]]
    return {"count": len(pending), "reminders": pending, "confirmed": len(reminders) - len(pending)}
