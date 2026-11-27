"""安答课表 OCR/VLM 识别准确度测试。

运行：
    .venv/Scripts/python.exe test/course_orc/doc/test_course_ocr_accuracy.py results.json

说明：
- 优先使用新架构 tool.course_ocr；若模块不存在则回退到旧 tool.image_understand，用于生成优化前基线。
- 本脚本不调用真实视觉模型，使用稳定的表格样板和提示词静态检查验证契约与架构效果。
"""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

try:
    from tool import course_ocr as impl
    ARCH = "modular"
except Exception:
    from tool import image_understand as impl
    ARCH = "legacy"

RESULTS = []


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


def cells_of(row):
    return len(re.findall(r"<t[dh]\b", row, flags=re.I))


VALID_HTML = """
<table>
<tr><th>节次</th><th>星期一</th><th>星期二</th><th>星期三</th><th>星期四</th><th>星期五</th><th>星期六</th><th>星期日</th></tr>
<tr><td>第1,2节</td><td>高数<br>教南101</td><td></td><td>英语<br>教北202</td><td></td><td></td><td></td><td></td></tr>
<tr><td>第3,4节</td><td></td><td>计算机<br>实验楼A</td><td></td><td>体育<br>操场</td><td></td><td></td><td></td></tr>
</table>
""".strip()

EXTRA_EMPTY_HTML = VALID_HTML.replace(
    "<td></td><td></td><td></td></tr>",
    "<td></td><td></td><td></td><td></td></tr>", 1)

COLLAPSED_HTML = VALID_HTML.replace(
    "<td>英语<br>教北202</td><td></td><td></td><td></td><td></td>",
    "<td>英语<br>教北202</td><td></td><td></td><td></td>", 1)

NO_HEADER_HTML = """
<table>
<tr><th>A</th><th>B</th><th>C</th><th>D</th><th>E</th><th>F</th><th>G</th><th>H</th></tr>
<tr><td>第1,2节</td><td>高数</td><td></td><td></td><td></td><td></td><td></td><td></td></tr>
</table>
""".strip()

NO_TABLE = "这张图片看不清，似乎是一张课程表。"

_WEEKDAYS = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
VALID_JSON = json.dumps({
    "headers": _WEEKDAYS,
    "schedule": [{
        "period": "第1,2节",
        "cells": {
            "星期一": {"course": "高数", "room": "教南101"},
            "星期二": None,
            "星期三": {"course": "英语", "room": "教北202"},
            "星期四": None,
            "星期五": None,
            "星期六": None,
            "星期日": None,
        },
    }],
}, ensure_ascii=False)
BAD_JSON = json.dumps({
    "headers": _WEEKDAYS,
    "schedule": [{
        "period": "第1,2节",
        "cells": {"星期一": {"course": "高数", "room": "教南101"}},
    }],
}, ensure_ascii=False)


def test_architecture():
    check("架构", "使用独立课表识别模块", "modular", ARCH)
    check("架构", "提供统一评估入口 evaluate_table", True,
          hasattr(impl, "evaluate_table"))
    check("架构", "提供 VLM JSON 评估入口", True,
          hasattr(impl, "evaluate_schedule_json"))


def test_sanitize():
    fenced = "```html\n" + VALID_HTML + "\n```"
    out = impl.sanitize_ocr_output(fenced)
    ok = out.startswith("<table") and out.endswith("</table>")
    record("清洗", "剥离 markdown 代码围栏", True, ok, ok, f"输出结尾：{out[-12:]}")

    dirty = "<table><tr><td><p>高数</p><sup>1</sup>//1</td></tr></table>"
    out = impl.sanitize_ocr_output(dirty)
    ok = "<p>" not in out and "<sup>" not in out and "//1" not in out
    record("清洗", "清理内联垃圾标签与角标", True, ok, ok)


def test_normalize():
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", EXTRA_EMPTY_HTML, re.S | re.I)
    before = [cells_of(r) for r in rows]
    normalized = impl.normalize_table_rows(EXTRA_EMPTY_HTML, before[0])
    after = [cells_of(r) for r in re.findall(r"<tr[^>]*>(.*?)</tr>", normalized, re.S | re.I)]
    check("归一化", "删除行尾多余空单元格", [8, 8, 8], after, str(before))

    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", VALID_HTML, re.S | re.I)
    nine_col = VALID_HTML.replace(
        "<td></td><td></td><td></td></tr>",
        "<td></td><td></td><td></td><td>额外课程</td></tr>", 1)
    out = impl.normalize_table_rows(nine_col, cells_of(rows[0]))
    after = [cells_of(r) for r in re.findall(r"<tr[^>]*>(.*?)</tr>", out, re.S | re.I)]
    record("归一化", "非空多余单元格不应被删除", True, 9 in after, 9 in after, str(after))


def test_validate():
    check("校验", "合法 8 列表格", True,
          impl.validate_table_alignment(VALID_HTML, 8))
    check("校验", "列坍缩表格", False,
          impl.validate_table_alignment(COLLAPSED_HTML, 8))
    check("校验", "无表格文本", False,
          impl.validate_table_alignment(NO_TABLE, 8))


def test_evaluate():
    evaluate = getattr(impl, "evaluate_table", None)
    if not evaluate:
        for name in ["合法课表", "多余空列可修复", "列坍缩拒绝", "缺少星期表头拒绝",
                     "无表格拒绝", "VLM合法JSON", "VLM缺列JSON"]:
            record("统一评估", name, "evaluate_*", "missing", False)
        return

    cases = [
        ("合法课表", VALID_HTML, True, None),
        ("多余空列可修复", EXTRA_EMPTY_HTML, True, None),
        ("列坍缩拒绝", COLLAPSED_HTML, False, "列数"),
        ("缺少星期表头拒绝", NO_HEADER_HTML, False, "表头"),
        ("无表格拒绝", NO_TABLE, False, "表格"),
    ]
    for name, text, expected_ok, reason_token in cases:
        result = evaluate(text)
        actual_ok = bool(result.get("ok"))
        reason = str(result.get("reason") or "")
        if expected_ok:
            ok = actual_ok and result.get("header_cols") == 8
        else:
            ok = (not actual_ok) and (reason_token in reason if reason_token else True)
        record("统一评估", name, {"ok": expected_ok}, {"ok": actual_ok, "reason": reason,
               "header_cols": result.get("header_cols")}, ok)

    evaluate_json = getattr(impl, "evaluate_schedule_json", None)
    if not evaluate_json:
        record("统一评估", "VLM合法JSON", True, "missing", False)
        record("统一评估", "VLM缺列JSON", False, "missing", False)
        return
    for name, text, expected_ok, reason_token in [
        ("VLM合法JSON", VALID_JSON, True, None),
        ("VLM缺列JSON", BAD_JSON, False, "cells"),
    ]:
        result = evaluate_json(text)
        actual_ok = bool(result.get("ok"))
        reason = str(result.get("reason") or "")
        ok = actual_ok if expected_ok else ((not actual_ok) and reason_token in reason)
        record("统一评估", name, {"ok": expected_ok},
               {"ok": actual_ok, "reason": reason}, ok)


def test_prompt_rules():
    data = json.loads(Path("AI/prompt.json").read_text(encoding="utf-8"))
    ocr = data["image_understand"]["ocr_transcribe"]
    vlm = data["image_understand"]["vlm_schedule"]
    rules = [
        ("OCR 先数表头列数", ocr, "先数清表头列数"),
        ("OCR 禁止合并单元格", ocr, "不要合并单元格"),
        ("OCR 空 td 规则", ocr, "<td></td>"),
        ("OCR 禁止左移", ocr, "向左移动"),
        ("OCR 只输出 table", ocr, "只输出一个 <table>"),
        ("VLM headers 字段", vlm, "headers"),
        ("VLM schedule 字段", vlm, "schedule"),
        ("VLM cells 字段", vlm, "cells"),
        ("VLM 空值用 null", vlm, "null"),
        ("VLM 逐列检查", vlm, "逐列"),
        ("VLM 禁止合并单元格", vlm, "不要合并单元格"),
        ("VLM 不确定标注", vlm, "？"),
    ]
    for name, prompt, token in rules:
        check("提示词覆盖", name, True, token in prompt, f"缺少：{token}")


def main():
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("results.json")
    test_architecture()
    test_sanitize()
    test_normalize()
    test_validate()
    test_evaluate()
    test_prompt_rules()

    passed = sum(1 for r in RESULTS if r["passed"])
    failed = len(RESULTS) - passed
    output.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "architecture": ARCH,
        "summary": {"total": len(RESULTS), "passed": passed, "failed": failed},
        "cases": RESULTS,
    }
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload["summary"], ensure_ascii=False))
    for r in RESULTS:
        if not r["passed"]:
            print("FAIL", r["category"], r["case"], "expected=", r["expected"],
                  "actual=", r["actual"], r["note"])
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
