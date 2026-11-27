"""课表识别纯逻辑模块：清洗、归一化、校验与统一评估。

该模块不依赖模型路由和数据库，便于单元测试；image_understand 只负责取图、调用模型和选择候选。
"""

import json
import re

_TR = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_TD = re.compile(r"<(td|th)[^>]*>(.*?)</\1>", re.S | re.I)
_WEEKDAY_TOKENS = (
    "星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日",
    "周一", "周二", "周三", "周四", "周五", "周六", "周日",
)
_SCHEDULE_KEYS = ("课表", "表格", "课程", "星期", "节次", "教室", "schedule", "table")


def is_schedule_question(question: str) -> bool:
    text = (question or "").lower()
    return any(k in text for k in _SCHEDULE_KEYS)


def sanitize_ocr_output(text: str) -> str:
    """剥离代码围栏和表格外噪声，只保留需要的输出主体。"""
    value = (text or "").strip()
    if value.startswith("```"):
        value = re.sub(r"^```[A-Za-z0-9_-]*\s*", "", value)
        value = re.sub(r"\s*```\s*$", "", value)

    table_match = re.search(r"<table\b.*?</table>", value, re.S | re.I)
    if table_match:
        value = table_match.group(0)

    value = re.sub(r"</?(sup|sub|img|p|b|strong|div|span)\b[^>]*>", "", value, flags=re.I)
    value = re.sub(r"//\d+", "", value)
    return value.strip()


def markdown_table_to_html(text: str) -> str:
    """把 Markdown 表格转成 HTML，兼容 OCR 模型更像 Markdown 的输出习惯。"""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    table_lines = [line for line in lines if line.count("|") >= 2]
    if not table_lines:
        return text or ""

    rows = []
    for line in table_lines:
        stripped = line[1:] if line.startswith("|") else line
        stripped = stripped[:-1] if stripped.endswith("|") else stripped
        cells = [cell.strip() for cell in stripped.split("|")]
        if all(re.fullmatch(r":?-{3,}:?", cell or "") for cell in cells):
            continue
        rows.append(cells)
    if not rows:
        return text or ""

    out = ["<table>"]
    for index, cells in enumerate(rows):
        tag = "th" if index == 0 else "td"
        out.append("<tr>" + "".join(f"<{tag}>{cell}</{tag}>" for cell in cells) + "</tr>")
    out.append("</table>")
    return "\n".join(out)


def count_cells(row_html: str) -> int:
    return len(_TD.findall(row_html or ""))


def _cell_inner(match) -> str:
    return match.group(2) or ""


def _empty_cell(inner: str) -> bool:
    return not re.sub(r"<br\s*/?>|&nbsp;?|\s", "", inner, flags=re.I).strip()


def normalize_table_rows(html: str, n_header_cols: int) -> str:
    """仅删除行尾多余的空单元格；非空多余单元格保留，避免把内容左移。"""
    out, last = [], 0
    for m in _TR.finditer(html or ""):
        out.append(html[last:m.start()])
        cells = [(c.group(0), _cell_inner(c)) for c in _TD.finditer(m.group(1))]
        if len(cells) > n_header_cols:
            kept = list(cells)
            while len(kept) > n_header_cols and _empty_cell(kept[-1][1]):
                kept.pop()
            out.append(f"<tr>{''.join(c[0] for c in kept)}</tr>")
        else:
            out.append(m.group(0))
        last = m.end()
    out.append(html[last:])
    return "".join(out)


def _has_weekday_header(row_html: str) -> bool:
    return any(token in (row_html or "") for token in _WEEKDAY_TOKENS)


def _detect_header_row(rows: list) -> tuple[int, str] | None:
    best_index, best_row, best_score = None, "", 0
    for index, row in enumerate(rows):
        score = sum(1 for token in _WEEKDAY_TOKENS if token in row)
        if score > best_score:
            best_index, best_row, best_score = index, row, score
    return (best_index, best_row) if best_index is not None and best_score > 0 else None


def validate_table_alignment(text: str, n_header_cols: int) -> bool:
    value = sanitize_ocr_output(text)
    rows = _TR.findall(value)
    if not rows:
        return False
    normalized = normalize_table_rows(value, n_header_cols)
    counts = [count_cells(row) for row in _TR.findall(normalized)]
    return all(count == n_header_cols for count in counts)


def evaluate_table(text: str) -> dict:
    """HTML 表格统一评估入口。"""
    value = sanitize_ocr_output(text)
    rows = _TR.findall(value)
    if not rows:
        return {"ok": False, "reason": "未识别到 HTML 表格", "normalized": value}

    detected = _detect_header_row(rows)
    if not detected:
        return {"ok": False, "reason": "缺少星期表头", "normalized": value}
    header_index, header_row = detected
    header_cols = count_cells(header_row)
    if header_cols < 2:
        return {"ok": False, "reason": "表头列数异常", "normalized": value}

    normalized = normalize_table_rows(value, header_cols)
    normalized_rows = _TR.findall(normalized)
    counts = [count_cells(row) for row in normalized_rows]
    if any(count != header_cols for count in counts):
        return {"ok": False, "reason": f"列数不一致：表头 {header_cols} 列，实际 {counts}",
                "header_cols": header_cols, "normalized": normalized}

    return {
        "ok": True,
        "reason": "",
        "normalized": normalized,
        "header_cols": header_cols,
        "header_index": header_index,
        "row_count": len(normalized_rows),
    }


def _parse_json(text: str) -> dict:
    value = (text or "").strip()
    if value.startswith("```"):
        value = re.sub(r"^```[A-Za-z0-9_-]*\s*", "", value)
        value = re.sub(r"\s*```\s*$", "", value)
    left, right = value.find("{"), value.rfind("}")
    if left < 0 or right <= left:
        return {}
    try:
        data = json.loads(value[left:right + 1])
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def evaluate_schedule_json(text: str) -> dict:
    """VLM JSON 输出统一评估入口。"""
    data = _parse_json(text)
    if not data:
        return {"ok": False, "reason": "未识别到 JSON", "normalized": text}

    headers = data.get("headers")
    schedule = data.get("schedule")
    if not isinstance(headers, list) or not headers:
        return {"ok": False, "reason": "缺少 headers", "normalized": text}
    if not isinstance(schedule, list) or not schedule:
        return {"ok": False, "reason": "缺少 schedule", "normalized": text}

    expected = set(str(h) for h in headers)
    for index, row in enumerate(schedule):
        if not isinstance(row, dict):
            return {"ok": False, "reason": f"schedule[{index}] 格式错误", "normalized": text}
        cells = row.get("cells")
        if not isinstance(cells, dict):
            return {"ok": False, "reason": f"schedule[{index}].cells 缺失", "normalized": text}
        actual = set(str(k) for k in cells.keys())
        if actual != expected:
            return {"ok": False, "reason": f"schedule[{index}].cells 与 headers 不一致",
                    "normalized": text}

    return {
        "ok": True,
        "reason": "",
        "normalized": json.dumps(data, ensure_ascii=False, indent=2),
        "headers": headers,
        "row_count": len(schedule),
    }


def evaluate_output(text: str) -> dict:
    """根据输出形态自动选择 HTML、Markdown 表格或 JSON 评估器。"""
    value = (text or "").strip()
    if "<table" in value.lower():
        return evaluate_table(value)
    if "|" in value and "---" in value:
        return evaluate_table(markdown_table_to_html(value))
    if value.startswith("{") or "```" in value:
        return evaluate_schedule_json(value)
    return {"ok": False, "reason": "输出既不是表格也不是 JSON", "normalized": value}
