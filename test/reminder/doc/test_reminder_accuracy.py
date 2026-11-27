"""安答提醒功能准确度测试：触发窗口、解析契约、通知内容与边界条件。

运行：
    .venv/Scripts/python.exe test/reminder/doc/test_reminder_accuracy.py results.json

说明：本脚本不调用真实大模型，模型解析部分通过 mock model_router.chat 验证
输出契约与下游入库逻辑；提示词覆盖度通过静态规则检查验证。
"""

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from Backend.database import Base
from Backend.models.reminder import Reminder
from Backend.models.user import User
from Backend.routes import reminder as reminder_route
from Backend.service import ics_service, reminder_service, schedule_service

FIXED = datetime(2026, 11, 27, 10, 0)
RESULTS = []


class FakeDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return FIXED


def record(category, name, expected, actual, ok, note=""):
    RESULTS.append({
        "category": category,
        "case": name,
        "expected": expected,
        "actual": actual,
        "passed": bool(ok),
        "note": note,
    })


def check(category, name, expected, actual, note=""):
    record(category, name, expected, actual, expected == actual, note)


def make_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def test_time_format():
    cases = [
        ("09:30", True, "标准两小时位"),
        ("9:05", True, "一位小时"),
        ("23:59", True, "当天最晚分钟"),
        ("24:00", False, "小时越界"),
        ("12:60", False, "分钟越界"),
        ("99:99", False, "双越界"),
        ("2026-11-27 08:05", True, "日期时间"),
        ("2026-02-30 10:00", False, "不存在的日期"),
        ("abc", False, "非时间文本"),
    ]
    for value, expected, note in cases:
        actual = reminder_service._check_time(value)
        check("时间格式", value, expected, actual, note)


def test_due_window():
    Session = make_db()
    db = Session()
    db.add_all([
        Reminder(user_id=1, reminder_type="整点提醒", reminder_time="10:00", is_done=0),
        Reminder(user_id=1, reminder_type="15分钟前", reminder_time="09:45", is_done=0),
        Reminder(user_id=1, reminder_type="31分钟前", reminder_time="09:29", is_done=0),
        Reminder(user_id=1, reminder_type="未来15分钟", reminder_time="10:15", is_done=0),
        Reminder(user_id=1, reminder_type="未来30分钟", reminder_time="10:30", is_done=0),
        Reminder(user_id=1, reminder_type="已完成", reminder_time="10:00", is_done=1),
        Reminder(user_id=1, reminder_type="无时间", reminder_time="", is_done=0),
        Reminder(user_id=1, reminder_type="今日日期时间", reminder_time="2026-11-27 09:50", is_done=0),
        Reminder(user_id=1, reminder_type="昨日日期时间", reminder_time="2026-11-26 10:00", is_done=0),
    ])
    db.commit()

    original = reminder_service.datetime
    reminder_service.datetime = FakeDatetime
    try:
        got = reminder_service.due_list(db, 1)["data"]
    finally:
        reminder_service.datetime = original
        db.close()

    names = {r["reminder_type"] for r in got}
    expected = {"整点提醒", "15分钟前", "今日日期时间"}
    record("触发时机", "到期窗口 at <= now <= at+30min", sorted(expected), sorted(names),
           expected == names, "固定当前时刻 2026-11-27 10:00")


def test_set_tool_contract():
    Session = make_db()
    db = Session()
    db.add(User(id=1, username="tester", email="tester@example.com",
                password_hash="x", is_active=True))
    db.commit()
    db.close()

    extraction_cases = [
        ("明早8点提醒我交高数作业",
         {"reminder_type": "交高数作业", "reminder_time": "2026-11-28 08:00"}),
        ("30分钟后提醒我做下一版",
         {"reminder_type": "做下一版", "reminder_time": "2026-11-27 10:30"}),
        ("今天9点提醒我开会",
         {"reminder_type": "开会", "reminder_time": "2026-11-28 09:00"}),
        ("下午3点半提醒我取快递",
         {"reminder_type": "取快递", "reminder_time": "2026-11-27 15:30"}),
        ("后天上午10点提醒我体检",
         {"reminder_type": "体检", "reminder_time": "2026-11-29 10:00"}),
        ("12月1日14点提醒我交材料",
         {"reminder_type": "交材料", "reminder_time": "2026-12-01 14:00"}),
        ("23:59提醒我提交报告",
         {"reminder_type": "提交报告", "reminder_time": "2026-11-27 23:59"}),
        ("每周一提醒我开会", {"error": "暂不支持重复提醒，请给出具体日期时间"}),
        ("提醒我喝水", {"error": "缺少提醒时间"}),
        ("10点提醒我", {"error": "缺少提醒内容"}),
    ]

    mock_map = {utterance: payload for utterance, payload in extraction_cases}
    original_datetime = reminder_service.datetime
    original_session = reminder_service.SessionLocal
    original_chat = reminder_service.model_router.chat
    original_ics = ics_service.reminder_ics_url

    reminder_service.datetime = FakeDatetime
    reminder_service.SessionLocal = Session
    ics_service.reminder_ics_url = lambda user, rid: "https://example.test/ics"

    def fake_chat(ability, messages):
        text = messages[-1]["content"]
        utterance = text.split("用户话术：", 1)[-1]
        payload = mock_map.get(utterance, {"error": "未识别话术"})
        return {"content": json.dumps(payload, ensure_ascii=False)}, "mock"

    reminder_service.model_router.chat = fake_chat

    try:
        for utterance, payload in extraction_cases:
            result = reminder_service.set_tool(utterance, 1)
            if "error" in payload:
                ok = not result.get("ok") and result.get("code") == 14
                actual = {"ok": result.get("ok"), "code": result.get("code")}
                expected = {"ok": False, "code": 14}
            else:
                ok = bool(result.get("ok")) and result["reminder"]["reminder_type"] == payload["reminder_type"] \
                     and result["reminder"]["reminder_time"] == payload["reminder_time"]
                actual = result.get("reminder") or result
                expected = payload
            record("解析入库", utterance, expected, actual, ok,
                   "mock 模型输出 + 真实字段校验/入库")
    finally:
        reminder_service.datetime = original_datetime
        reminder_service.SessionLocal = original_session
        reminder_service.model_router.chat = original_chat
        ics_service.reminder_ics_url = original_ics


def test_prompt_rules():
    prompt = reminder_service.REMIND_PROMPT
    rules = [
        ("只输出 JSON", "只输出 JSON 本身"),
        ("严格时间格式", "HH:MM"),
        ("日期时间格式", "YYYY-MM-DD HH:MM"),
        ("上午下午映射", "上午/下午/晚上"),
        ("相对时间向上取整", "向上取整"),
        ("不支持重复提醒", "暂不支持重复提醒"),
        ("X月X日识别", "X月X日"),
        ("多事项需澄清", "多个事项"),
        ("提醒内容去噪", "不要包含"),
    ]
    for name, token in rules:
        check("提示词覆盖", name, True, token in prompt, f"缺少规则标记：{token}")


def test_notification_content():
    source = Path("Frontend/pages/agent_ai.html").read_text(encoding="utf-8")
    static_checks = [
        ("普通提醒前缀", "⏰ 时间到啦："),
        ("课前提醒前缀", "📚 课前提醒（还有10分钟上课）："),
        ("通知去重标签", "tag: 'reminder-' + r.id"),
        ("系统通知标题", "⏰ 安答提醒"),
    ]
    for name, token in static_checks:
        check("通知内容", name, True, token in source, f"缺少：{token}")

    def body(reminder):
        return reminder["reminder_type"] + (
            "（" + reminder["reminder_time"] + "）" if reminder["reminder_time"] else "")

    cases = [
        ({"reminder_type": "交作业", "reminder_time": "10:00"}, "交作业（10:00）"),
        ({"reminder_type": "喝水", "reminder_time": ""}, "喝水"),
    ]
    for reminder, expected in cases:
        check("通知内容", "通知正文拼接", expected, body(reminder))


def test_preclass_boundary():
    course = SimpleNamespace(id=7, name="高等数学", classroom="明理楼A101",
                             start_slot=3, end_slot=4)  # 10:00 上课
    original_route_datetime = reminder_route.datetime
    original_due = reminder_service.due_list
    original_list = schedule_service._list

    reminder_service.due_list = lambda db, user_id: {"ok": True, "data": []}
    schedule_service._list = lambda db, user_id, weekday: [course]

    try:
        for label, now, expected_count in [
            ("课前10分钟", datetime(2026, 11, 27, 9, 50), 1),
            ("上课整点", datetime(2026, 11, 27, 10, 0), 1),
            ("课前11分钟", datetime(2026, 11, 27, 9, 49), 0),
            ("上课后1分钟", datetime(2026, 11, 27, 10, 1), 0),
        ]:
            class ScopedDatetime(FakeDatetime):
                @classmethod
                def now(cls, tz=None):
                    return now

            reminder_route.datetime = ScopedDatetime
            res = reminder_route.due_reminders(
                user=SimpleNamespace(id=1), db=None)
            actual = len(res.get("data") or [])
            check("课前提醒边界", label, expected_count, actual)
    finally:
        reminder_route.datetime = original_route_datetime
        reminder_service.due_list = original_due
        schedule_service._list = original_list


def main():
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("results.json")
    test_time_format()
    test_due_window()
    test_set_tool_contract()
    test_prompt_rules()
    test_notification_content()
    test_preclass_boundary()

    passed = sum(1 for r in RESULTS if r["passed"])
    failed = len(RESULTS) - passed
    payload = {
        "fixed_now": FIXED.strftime("%Y-%m-%d %H:%M"),
        "summary": {"total": len(RESULTS), "passed": passed, "failed": failed},
        "cases": RESULTS,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload["summary"], ensure_ascii=False))
    for r in RESULTS:
        if not r["passed"]:
            print("FAIL", r["category"], r["case"], "expected=", r["expected"],
                  "actual=", r["actual"])
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
