"""使用 SiliconFlow 真实模型测试课表 OCR。

运行：
    .venv/Scripts/python.exe test/course_orc/doc/run_live_test.py

输出：
    live_results.json       结构化准确率结果
    live_raw_outputs.json   模型原始文本输出（不含密钥）
"""

import argparse
import base64
import html
import json
import os
import re
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from Backend.config import _load_env
from tool import course_ocr

_load_env()

OUT = Path(__file__).resolve().parent
IMAGE = OUT / "sample_course_table.png"
EXPECTED = OUT / "sample_course_table_expected.json"
PROMPTS = OUT.parent.parent.parent / "AI" / "prompt.json"
ENDPOINT = "https://api.siliconflow.cn/v1/chat/completions"

MODELS = [
    "Qwen/Qwen3.5-4B",
    "deepseek-ai/DeepSeek-OCR",
    "PaddlePaddle/PaddleOCR-VL-1.5",
]

PROMPT_KEYS = ["ocr_transcribe", "ocr_markdown", "ocr_simple", "vlm_schedule"]

_TR = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_TD = re.compile(r"<(td|th)[^>]*>(.*?)</\1>", re.S | re.I)


def norm_text(value):
    return re.sub(r"\s+", "", html.unescape(str(value or ""))).strip()


def norm_period(value):
    nums = re.findall(r"\d+", str(value or ""))
    return ",".join(nums[:2]) if nums else norm_text(value)


def clean_cell(value):
    text = re.sub(r"<br\s*/?>", "\n", str(value or ""), flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    lines = [norm_text(line) for line in text.split("\n")]
    return [line for line in lines if line]


def expected_map():
    data = json.loads(EXPECTED.read_text(encoding="utf-8"))
    result = {}
    for period, cells in data["cells"].items():
        result[norm_period(period)] = {
            weekday: (None if value is None else
                      (norm_text(value.get("course", "")), norm_text(value.get("room", ""))))
            for weekday, value in cells.items()
        }
    return result, data["headers"]


def parse_html_output(text, weekdays):
    rows = _TR.findall(text)
    if not rows:
        return {}
    header_cells = [clean_cell(c.group(2)) for c in _TD.finditer(rows[0])]
    labels = [cell[0] if cell else "" for cell in header_cells]
    ordered_weekdays = []
    for label in labels[1:]:
        matched = next((w for w in weekdays if w in label), None)
        ordered_weekdays.append(matched or label)
    result = {}
    for row in rows[1:]:
        cells = [clean_cell(c.group(2)) for c in _TD.finditer(row)]
        if not cells:
            continue
        period = norm_period(cells[0][0] if cells[0] else "")
        result[period] = {}
        for index, weekday in enumerate(ordered_weekdays, start=1):
            result[period][weekday] = tuple(cells[index]) if index < len(cells) and cells[index] else None
    return result


def parse_json_output(text):
    try:
        data = json.loads(text)
    except Exception:
        left, right = text.find("{"), text.rfind("}")
        try:
            data = json.loads(text[left:right + 1])
        except Exception:
            return {}
    result = {}
    for row in data.get("schedule") or []:
        if not isinstance(row, dict):
            continue
        period = norm_period(row.get("period"))
        cells = row.get("cells") or {}
        parsed = {}
        for weekday, value in cells.items():
            if value is None:
                parsed[weekday] = None
            elif isinstance(value, dict):
                parts = [norm_text(value.get("course")), norm_text(value.get("room"))]
                parsed[weekday] = tuple(p for p in parts if p) or None
            else:
                parsed[weekday] = tuple(clean_cell(value)) or None
        result[period] = parsed
    return result


def score_output(text, prompt_key, expected, weekdays):
    evaluation = course_ocr.evaluate_output(text)
    if prompt_key == "vlm_schedule":
        actual = parse_json_output(evaluation.get("normalized") or text)
    else:
        actual = parse_html_output(evaluation.get("normalized") or text, weekdays)

    stats = {
        "evaluation_ok": bool(evaluation.get("ok")),
        "evaluation_reason": evaluation.get("reason", ""),
        "expected_cells": 0,
        "cell_exact": 0,
        "course_exact": 0,
        "room_exact": 0,
        "empty_exact": 0,
        "mismatches": [],
    }
    for period, weekday_map in expected.items():
        for weekday, exp in weekday_map.items():
            stats["expected_cells"] += 1
            act = actual.get(period, {}).get(weekday) or ()
            if exp is None:
                if not act:
                    stats["empty_exact"] += 1
                    stats["cell_exact"] += 1
                else:
                    stats["mismatches"].append(f"{period}/{weekday}: 期望空，实际 {act}")
                continue
            exp_course, exp_room = exp
            act_course = act[0] if act else ""
            act_room = act[1] if len(act) > 1 else ""
            course_ok = norm_text(act_course) == exp_course
            room_ok = norm_text(act_room) == exp_room
            if course_ok:
                stats["course_exact"] += 1
            if room_ok:
                stats["room_exact"] += 1
            if course_ok and room_ok:
                stats["cell_exact"] += 1
            else:
                stats["mismatches"].append(
                    f"{period}/{weekday}: 期望 {exp}，实际 {act}")
    total = stats["expected_cells"] or 1
    stats["cell_accuracy"] = round(stats["cell_exact"] / total, 4)
    return stats


def call_model(model, prompt_text, api_key):
    image_b64 = base64.b64encode(IMAGE.read_bytes()).decode()
    payload = {
        "model": model,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_b64}"}},
                {"type": "text", "text": prompt_text},
            ],
        }],
        "temperature": 0,
        "max_tokens": 4096,
    }
    started = time.monotonic()
    try:
        response = httpx.post(ENDPOINT, headers={"Authorization": f"Bearer {api_key}"},
                              json=payload, timeout=180)
        elapsed = round(time.monotonic() - started, 2)
        if response.status_code >= 400:
            return {"ok": False, "status": response.status_code, "elapsed": elapsed,
                    "content": "", "error": response.text[:500]}
        data = response.json()
        content = (data.get("choices") or [{}])[0].get("message", {}).get("content") or ""
        usage = data.get("usage") or {}
        return {"ok": True, "status": response.status_code, "elapsed": elapsed,
                "content": content, "usage": usage}
    except Exception as exc:
        return {"ok": False, "status": 0, "elapsed": round(time.monotonic() - started, 2),
                "content": "", "error": str(exc)[:500]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="*", default=MODELS)
    parser.add_argument("--prompts", nargs="*", default=PROMPT_KEYS)
    parser.add_argument("--prefix", default="live")
    args = parser.parse_args()

    api_key = os.environ.get("SILICONFLOW_API_KEY", "")
    if not api_key:
        raise SystemExit("SILICONFLOW_API_KEY 未配置")

    prompts = json.loads(PROMPTS.read_text(encoding="utf-8"))["image_understand"]
    expected, weekdays = expected_map()
    results, raw_outputs = [], {}

    for model in args.models:
        for prompt_key in args.prompts:
            response = call_model(model, prompts[prompt_key], api_key)
            raw_outputs[f"{model}::{prompt_key}"] = response
            item = {
                "model": model,
                "prompt": prompt_key,
                "http_ok": response["ok"],
                "http_status": response["status"],
                "elapsed": response["elapsed"],
                "usage": response.get("usage", {}),
            }
            if response["ok"]:
                item.update(score_output(response["content"], prompt_key, expected, weekdays))
            else:
                item["error"] = response.get("error", "")
            results.append(item)
            print(model, prompt_key, "ok=", response["ok"],
                  "eval=", item.get("evaluation_ok"), "acc=", item.get("cell_accuracy"))

    results_path = OUT / f"{args.prefix}_results.json"
    raw_path = OUT / f"{args.prefix}_raw_outputs.json"
    results_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    raw_path.write_text(json.dumps(raw_outputs, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"saved {results_path.name} and {raw_path.name}")


if __name__ == "__main__":
    main()
