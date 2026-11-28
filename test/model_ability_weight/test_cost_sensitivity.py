# -*- coding: utf-8 -*-
"""成本敏感度评分单元测试 + 46 点三维回放。

运行：python test/model_ability_weight/test_cost_sensitivity.py
报告：test/model_ability_weight/doc/04_成本敏感度回放报告.md
"""
import sys
from pathlib import Path

TEST_DIR = Path(__file__).resolve().parent
DOC_DIR = TEST_DIR / "doc"
ROOT = TEST_DIR.parent.parent
sys.path.insert(0, str(TEST_DIR))
sys.path.insert(0, str(ROOT))

from AI import model_router  # noqa: E402
from test_weight_ratio import ABILITIES, GRID, SPEED_MODES, load_stats  # noqa: E402

SENSITIVITIES = (0, 4, 5, 10)
COST_W = 0.05


def unit_checks() -> dict:
    checks = {}
    for price, expected in [(0, 0), (7.5, 5), (15, 10), (30, 10), (-5, 0)]:
        got = round(model_router.cost_penalty(price), 6)
        checks[f"P({price})={expected}"] = abs(got - expected) < 1e-9

    model = {"model_id": "unit:m", "ability_weights": {"chat": 9.0}, "price": 15}
    user_default = model_router.set_user_context({})
    score_default = model_router.model_score(model, "chat")
    model_router.reset_user_context(user_default)
    legacy = model_router.QUALITY_W * 9.0 + model_router.SPEED_W * 8
    checks["s=0 退化为原两因子公式"] = abs(score_default - legacy) < 1e-9

    # 翻盘阈值：ΔA=2.5、ΔS=0、ΔP=10 时，需 λ>0.2175，即 s>4.35
    high = {"model_id": "unit:high", "ability_weights": {"chat": 10.0}, "price": 15}
    low = {"model_id": "unit:low", "ability_weights": {"chat": 7.5}, "price": 0}
    flips = {}
    for s in SENSITIVITIES:
        token = model_router.set_user_context({"cost_sensitivity": s})
        hs = model_router.model_score(high, "chat")
        ls = model_router.model_score(low, "chat")
        model_router.reset_user_context(token)
        flips[s] = ls > hs
    checks["s=0 不翻盘"] = flips[0] is False
    checks["s=4 未过阈值不翻盘"] = flips[4] is False
    checks["s=5 过阈值翻盘"] = flips[5] is True
    checks["s=10 翻盘"] = flips[10] is True
    checks["P 饱和后 15 元与 30 元等价"] = (
        model_router.cost_penalty(15) == model_router.cost_penalty(30) == 10)
    return checks


def replay_price(model: dict) -> float:
    # 回放用模拟价格：能力分越高越贵，15 元处饱和
    return round(model["weight"] * 2.0, 2)


def first_choice(models: list, quality_w: float, mode: str, s: int) -> dict:
    speed_w = 1 - quality_w
    lam = s * COST_W
    def score(m):
        p = min(10, replay_price(m) / 15 * 10)
        return quality_w * m["weight"] + speed_w * m["sp_" + mode] - lam * p
    return max(models, key=lambda m: (score(m), m["quality"]))


def replay(stats: dict) -> dict:
    baselines = {}
    for q in GRID:
        for mode in SPEED_MODES:
            for ability in ABILITIES:
                baselines[(q, mode, ability)] = first_choice(stats[ability], q, mode, 0)["mid"]

    out = {}
    for s in SENSITIVITIES:
        flips, catastrophic = 0, 0
        for q in GRID:
            for mode in SPEED_MODES:
                for ability in ABILITIES:
                    top = first_choice(stats[ability], q, mode, s)
                    if top["mid"] != baselines[(q, mode, ability)]:
                        flips += 1
                    best_q = max(m["quality"] for m in stats[ability])
                    if top["quality"] < 0.5 * best_q or top["sr"] < 0.5:
                        catastrophic += 1
        out[s] = {"flips": flips, "catastrophic": catastrophic}
    return out


def main() -> int:
    checks = unit_checks()
    stats = load_stats()
    results = replay(stats)
    checks["s=0 回放零翻盘"] = results[0]["flips"] == 0
    checks["翻盘数随敏感度单调不减"] = all(
        results[SENSITIVITIES[i]]["flips"] <= results[SENSITIVITIES[i + 1]]["flips"]
        for i in range(len(SENSITIVITIES) - 1))
    checks["s=10 回放发生翻盘"] = results[10]["flips"] > 0

    lines = [
        "# 成本敏感度评分 · 单元断言与 46 点三维回放报告", "",
        "## 评分公式", "",
        "`score = 0.87 × A + 0.13 × S − λ × P`，`λ = s × 0.05`，"
        "`P = min(10, price / 15 × 10)`。", "",
        "## 翻盘阈值样例", "",
        "- 高价模型：A=10、S=8、price=15（P=10）",
        "- 低价模型：A=7.5、S=8、price=0",
        "- 翻盘条件：`λ × 10 > 0.87 × 2.5 = 2.175`，即 `s > 4.35`", "",
        "预期：s=0/4 不翻盘，s=5/10 翻盘。", "",
        "## 三维回放", "",
        "| 敏感度 s | λ | 相对 s=0 翻盘数 | 灾难性首选数 |",
        "|---:|---:|---:|---:|",
    ]
    for s in SENSITIVITIES:
        lines.append(f"| {s} | {s * COST_W:.2f} | {results[s]['flips']} | "
                     f"{results[s]['catastrophic']} |")
    lines += ["", "## 断言结果", ""]
    for name, ok in checks.items():
        lines.append(f"- {'PASS' if ok else 'FAIL'} {name}")
    lines.append("")

    DOC_DIR.mkdir(parents=True, exist_ok=True)
    report = DOC_DIR / "04_成本敏感度回放报告.md"
    report.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
