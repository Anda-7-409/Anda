# -*- coding: utf-8 -*-
"""模型能力权重分比回放测试。

用 test/results/raw.csv 的实测数据回放不同「质量分 : 等待分」系数，
在三种等待分口径下检查首选模型是否可靠，并给出推荐分比。

运行：python test/model_ability_weight/test_weight_ratio.py
报告：test/model_ability_weight/doc/03_自动回放报告.md
"""
import ast
import csv
import json
import math
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

TEST_DIR = Path(__file__).resolve().parent
DOC_DIR = TEST_DIR / "doc"
ROOT = TEST_DIR.parent.parent
RAW_CSV = ROOT / "test" / "results" / "raw.csv"
MODELS_JSON = ROOT / "AI" / "models.json"
ROUTER_PY = ROOT / "AI" / "model_router.py"

ABILITIES = ("chat", "tool_use", "code", "reasoning")
SPEED_MODES = ("probe", "rank", "log")
GRID = [round(0.50 + i * 0.01, 2) for i in range(46)]  # 0.50 ~ 0.95
BASELINE_W = 0.70
QUALITY_FIRST_MIN = 0.70  # 产品定位：质量优先，速度只做同档 tie-break

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def load_router_weights() -> tuple:
    """从 AI/model_router.py 读取生效的 QUALITY_W / SPEED_W（不导入模块，避免副作用）。"""
    tree = ast.parse(ROUTER_PY.read_text(encoding="utf-8"))
    found = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id in ("QUALITY_W", "SPEED_W"):
                found[target.id] = float(ast.literal_eval(node.value))
    if "QUALITY_W" not in found or "SPEED_W" not in found:
        raise AssertionError("AI/model_router.py 未找到 QUALITY_W / SPEED_W 常量")
    return found["QUALITY_W"], found["SPEED_W"]


def load_stats() -> dict:
    """按 (ability, model_id) 汇总实测准确率、成功率、TTFT P50 和等待分。"""
    registry = {m["model_id"]: m for m in
                json.loads(MODELS_JSON.read_text(encoding="utf-8"))["models"]}
    grouped = defaultdict(list)
    with RAW_CSV.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            grouped[(row["ability"], row["model_id"])].append(row)

    stats = defaultdict(list)
    for (ability, mid), rows in grouped.items():
        weight = (registry.get(mid, {}).get("ability_weights") or {}).get(ability, 0)
        if weight <= 0:
            continue
        ok = [r for r in rows if r.get("ok") == "True"]
        sr = len(ok) / len(rows)
        acc = st.mean(float(r["score"]) for r in ok) * 100 if ok else 0.0
        ttfts = [float(r["ttft_s"]) for r in ok if r.get("ttft_s") not in ("", None)]
        ttft = st.median(ttfts) if ttfts else float("inf")
        stats[ability].append({
            "mid": mid, "weight": weight, "sr": sr, "acc": acc,
            "ttft": ttft, "quality": sr * acc,
        })

    # 三种等待分口径：probe=线上探活（失败记 0）；rank=能力内名次；log=对数归一化
    for ability, models in stats.items():
        for m in models:
            m["sp_probe"] = m["sr"] * max(1, min(10, round(10 - m["ttft"])))
        ordered = sorted(models, key=lambda x: x["ttft"])
        n = len(ordered)
        for i, m in enumerate(ordered):
            m["sp_rank"] = 10 - 9 * i / (n - 1) if n > 1 else 10.0
        logs = [math.log(m["ttft"]) for m in models if m["ttft"] > 0]
        lo, hi = (min(logs), max(logs)) if logs else (0.0, 0.0)
        for m in models:
            m["sp_log"] = (
                10 - 9 * (math.log(m["ttft"]) - lo) / (hi - lo)
                if hi > lo and m["ttft"] > 0 else 10.0
            )
    return dict(stats)


def first_choice(models: list, quality_w: float, mode: str) -> dict:
    """与 model_router._chain 同形：综合分降序，质量分做并列裁决。"""
    return max(models, key=lambda m: (
        quality_w * m["weight"] + (1 - quality_w) * m["sp_" + mode], m["quality"]))


def evaluate(stats: dict, quality_w: float) -> dict:
    """返回灾难性首选次数、平均期望正确率、平均 TTFT、各口径下首选明细。"""
    catastrophic, qualities, latencies, tops = 0, [], [], {}
    for mode in SPEED_MODES:
        for ability in ABILITIES:
            models = stats[ability]
            top = first_choice(models, quality_w, mode)
            best_q = max(m["quality"] for m in models)
            bad = top["quality"] < 0.5 * best_q or top["sr"] < 0.5
            catastrophic += int(bad)
            qualities.append(top["quality"])
            latencies.append(top["ttft"])
            tops[(mode, ability)] = top
    return {
        "catastrophic": catastrophic,
        "mean_quality": sum(qualities) / len(qualities),
        "mean_ttft": sum(latencies) / len(latencies),
        "tops": tops,
    }


def tool_use_quality(stats: dict, quality_w: float) -> float:
    """三种速度口径下 tool_use 首选期望正确率的最小值（FC 链路可靠性下限）。"""
    best = max(m["quality"] for m in stats["tool_use"])
    return min(first_choice(stats["tool_use"], quality_w, mode)["quality"]
               for mode in SPEED_MODES) / best


def accepted_weights(stats: dict) -> list:
    """质量优先约束下，灾难性首选不超过 2 次且 tool_use 首选达到最优质量 90% 的分比。

    2 次上限对应 chat 在两种归一化速度口径下仍会选中低成功率模型；这是
    models.json 质量分未计入成功率导致的残留问题，无法仅靠调整系数消除。
    """
    return [w for w in GRID if w >= QUALITY_FIRST_MIN
            and evaluate(stats, w)["catastrophic"] <= 2
            and tool_use_quality(stats, w) >= 0.90]


def fmt_top(top: dict) -> str:
    return f"{top['mid']}（Q={top['quality']:.1f}%, SR={top['sr']:.0%}, TTFT={top['ttft']:.2f}s）"


def main() -> int:
    if not RAW_CSV.exists():
        print(f"找不到实测数据：{RAW_CSV}")
        return 1
    stats = load_stats()
    quality_w, speed_w = load_router_weights()
    accepted = accepted_weights(stats)
    if not accepted:
        print("[FAIL] 没有找到满足约束的分比")
        return 1
    recommended = round((accepted[0] + accepted[-1]) / 2, 2)
    baseline = evaluate(stats, BASELINE_W)
    current = evaluate(stats, quality_w)
    checks = {
        "分比之和为 1": abs(quality_w + speed_w - 1.0) < 1e-9,
        "质量优先": quality_w >= QUALITY_FIRST_MIN,
        "生效分比位于推荐区间": accepted[0] <= quality_w <= accepted[-1],
        "推荐分比取区间中点": abs(recommended - quality_w) < 0.005,
        "灾难性首选不超过 2 次": current["catastrophic"] <= 2,
        "灾难性首选少于 7/3": current["catastrophic"] < baseline["catastrophic"],
        "线上探活口径首选链无回归": all(
            current["tops"][("probe", ab)]["mid"] == baseline["tops"][("probe", ab)]["mid"]
            for ab in ABILITIES),
    }

    lines = [
        "# 模型能力权重分比 · 自动回放报告", "",
        f"- 数据源：`test/results/raw.csv`（{sum(len(v) for v in stats.values())} 组模型×能力）",
        f"- 生效分比：质量 {quality_w:.2f} / 速度 {speed_w:.2f}",
        f"- 推荐区间：{accepted[0]:.2f} ~ {accepted[-1]:.2f}，中点 {recommended:.2f}", "",
        "## 分比扫描", "",
        "| 质量权重 | 灾难性首选数 | 平均期望正确率 | 平均 TTFT | tool_use 质量下限 |",
        "|---|---|---|---|---|",
    ]
    for w in (0.60, 0.70, 0.80, 0.85, 0.87, 0.90, 0.95):
        r = evaluate(stats, w)
        lines.append(f"| {w:.2f} | {r['catastrophic']} | {r['mean_quality']:.1f}% | "
                     f"{r['mean_ttft']:.2f}s | {tool_use_quality(stats, w):.0%} |")
    lines += ["", "## 首选模型对照", "",
              "| 速度口径 | 能力 | 7/3 基线 | 当前分比 |", "|---|---|---|---|"]
    for mode in SPEED_MODES:
        for ability in ABILITIES:
            lines.append(f"| {mode} | {ability} | {fmt_top(baseline['tops'][(mode, ability)])} | "
                         f"{fmt_top(current['tops'][(mode, ability)])} |")
    lines += ["", "## 断言结果", ""]
    for name, ok in checks.items():
        lines.append(f"- {'PASS' if ok else 'FAIL'} {name}")
    lines.append("")

    DOC_DIR.mkdir(parents=True, exist_ok=True)
    report = DOC_DIR / "03_自动回放报告.md"
    report.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    print(f"已写入 {report}")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
