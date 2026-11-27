"""生成固定课表样图与标准答案，用于真实模型 OCR 测试。"""

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent
IMAGE_PATH = OUT / "sample_course_table.png"
EXPECTED_PATH = OUT / "sample_course_table_expected.json"

HEADERS = ["节次", "星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
PERIODS = ["第1,2节", "第3,4节", "第5,6节", "第7,8节"]
CELLS = [
    ["高等数学\n教南101", "", "大学英语\n教北202", "", "", "", ""],
    ["", "计算机组成原理\n实验楼A305", "", "体育\n操场", "", "", ""],
    ["线性代数\n教南205", "", "Python程序设计\n信息楼301", "", "", "", ""],
    ["", "", "数据库原理\n信息楼302", "", "形势政策\n教南108", "", ""],
]

FONT_PATH = Path("C:/Windows/Fonts/msyh.ttc")


def load_font(size):
    if FONT_PATH.exists():
        return ImageFont.truetype(str(FONT_PATH), size)
    return ImageFont.load_default()


def main():
    col_widths = [170] + [205] * 7
    row_height = 120
    header_height = 80
    margin = 40
    width = sum(col_widths) + margin * 2
    height = header_height + row_height * len(PERIODS) + margin * 2

    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    font = load_font(26)
    header_font = load_font(28)

    x_lines = [margin]
    for w in col_widths:
        x_lines.append(x_lines[-1] + w)
    y_lines = [margin, margin + header_height]
    for _ in PERIODS:
        y_lines.append(y_lines[-1] + row_height)

    for x in x_lines:
        draw.line([(x, margin), (x, y_lines[-1])], fill=(45, 45, 45), width=2)
    for y in y_lines:
        draw.line([(x_lines[0], y), (x_lines[-1], y)], fill=(45, 45, 45), width=2)

    for col, text in enumerate(HEADERS):
        x = x_lines[col] + 10
        y = margin + 18
        draw.multiline_text((x, y), text, font=header_font, fill=(20, 20, 20))

    for row, period in enumerate(PERIODS):
        y = y_lines[row + 1] + 10
        draw.multiline_text((x_lines[0] + 10, y), period, font=font, fill=(20, 20, 20))
        for col, content in enumerate(CELLS[row], start=1):
            if content:
                draw.multiline_text((x_lines[col] + 10, y), content, font=font,
                                    fill=(20, 20, 20), spacing=8)

    image.save(IMAGE_PATH)

    expected_cells = {}
    for row, period in enumerate(PERIODS):
        expected_cells[period] = {}
        for col, weekday in enumerate(HEADERS[1:]):
            text = CELLS[row][col]
            if not text:
                expected_cells[period][weekday] = None
                continue
            lines = text.split("\n")
            expected_cells[period][weekday] = {
                "course": lines[0],
                "room": lines[1] if len(lines) > 1 else "",
            }

    EXPECTED_PATH.write_text(json.dumps({
        "headers": HEADERS[1:],
        "periods": PERIODS,
        "cells": expected_cells,
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"saved: {IMAGE_PATH}")
    print(f"saved: {EXPECTED_PATH}")


if __name__ == "__main__":
    main()
