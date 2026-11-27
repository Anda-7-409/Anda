# -*- coding: utf-8 -*-
"""开发用：自适应（CAT）能力测试原型 —— 数据校准 / 离线回放 / 参数寻优。

开发阶段可用全量实测数据（test/results/raw.csv）无限回放，
最终目的是挑出「最少请求达到最准确能力估计」的配置，再固化为 output/ 中的脚本。

用法：
    python dev_adaptive.py calibrate
    python dev_adaptive.py replay
"""
import ast
import csv
import json
import math
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
RAW = ROOT / "test" / "results" / "raw.csv"
CASES_DIR = ROOT / "test" / "cases"
OUT = HERE / "dev_bank.json"
ABILITIES = ("chat", "tool_use", "code", "reasoning")

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def sigmoid(x):
    x = max(-30.0, min(30.0, x))
    return 1.0 / (1.0 + math.exp(-x))


def logit(p):
    p = min(1 - 1e-6, max(1e-6, p))
    return math.log(p / (1 - p))


# ---------- 数据 ----------
def load_responses():
    """(ability, model_id) -> case_id -> [score, ...]（失败轮次计 0）"""
    data = defaultdict(lambda: defaultdict(list))
    with RAW.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            ab, mid, cid = row["ability"], row["model_id"], row["case_id"]
            data[(ab, mid)][cid].append(float(row["score"]))
    return data


def load_cases():
    out = {}
    for ab in ABILITIES:
        out[ab] = json.loads((CASES_DIR / f"{ab}.json").read_text("utf-8"))
    return out


def ground_truth(data):
    """全量实测期望正确率 Q = 所有轮次得分均值（含失败=0）"""
    out = {}
    for key, cases in data.items():
        vals = [y for ys in cases.values() for y in ys]
        out[key] = sum(vals) / len(vals) if vals else 0.0
    return out


# ---------- 题库校准（leave-one-model-out） ----------
def fit_bank(ability, cases, data, exclude=None, iters=30):
    """1PL IRT：P(y=1|theta,b)=sigmoid(theta-b)，交替 Newton 估计 theta/b。
    返回 case_id -> {"b": 难度, "p": 经验通过率, "cost": 提示字符数}
    """
    models = [mid for (ab, mid), cs in data.items()
              if ab == ability and mid != exclude and cs]
    if len(models) < 2:
        # 样本不足时退化为经验通过率
        return empirical_bank(ability, cases, data, exclude)

    obs = []  # (model_idx, case_id, y)
    for mi, mid in enumerate(models):
        for cid, ys in data[(ability, mid)].items():
            obs.append((mi, cid, sum(ys) / len(ys)))
    ids = [c["id"] for c in cases]
    idx = {cid: i for i, cid in enumerate(ids)}
    by_item = defaultdict(list)
    by_model = defaultdict(list)
    for mi, cid, y in obs:
        if cid in idx:
            by_item[idx[cid]].append((mi, y))
            by_model[mi].append((idx[cid], y))

    theta = [0.0] * len(models)
    b = [0.0] * len(ids)
    for ii in range(len(ids)):
        ys = [y for _, y in by_item[ii]]
        if ys:
            b[ii] = max(-4.0, min(4.0, -logit(sum(ys) / len(ys))))

    for _ in range(iters):
        for ii in range(len(ids)):
            pairs = by_item[ii]
            if not pairs:
                continue
            for _ in range(20):
                ps = [sigmoid(theta[mi] - b[ii]) for mi, _ in pairs]
                g = sum(p - y for p, (_, y) in zip(ps, pairs)) + b[ii] / 4.0
                h = -sum(p * (1 - p) for p in ps) - 1.0 / 4.0
                step = -g / h
                b[ii] = max(-5.0, min(5.0, b[ii] + step))
                if abs(step) < 1e-7:
                    break
        for mi in range(len(models)):
            pairs = by_model[mi]
            if not pairs:
                continue
            for _ in range(20):
                ps = [sigmoid(theta[mi] - b[ii]) for ii, _ in pairs]
                g = sum(y - p for p, (_, y) in zip(ps, pairs)) - theta[mi] / 4.0
                h = -sum(p * (1 - p) for p in ps) - 1.0 / 4.0
                step = -g / h
                theta[mi] = max(-5.0, min(5.0, theta[mi] + step))
                if abs(step) < 1e-7:
                    break
        # theta / b 整体平移不改变似然，显式居中以保证可辨识与数值稳定
        shift = sum(theta) / len(theta)
        theta = [t - shift for t in theta]
        b = [x + shift for x in b]

    bank = {}
    for c in cases:
        ii = idx[c["id"]]
        ys = [y for _, y in by_item[ii]]
        bank[c["id"]] = {
            "b": round(b[ii], 4),
            "p": round(sum(ys) / len(ys), 4) if ys else 0.5,
            "cost": len(c["utterance"]),
        }
    return bank


def empirical_bank(ability, cases, data, exclude=None):
    bank = {}
    for c in cases:
        ys = []
        for (ab, mid), cs in data.items():
            if ab == ability and mid != exclude and c["id"] in cs:
                ys.extend(cs[c["id"]])
        p = sum(ys) / len(ys) if ys else 0.5
        bank[c["id"]] = {"b": round(-logit(p), 4), "p": round(p, 4),
                         "cost": len(c["utterance"])}
    return bank


# ---------- 自适应估计 ----------
def posterior(theta, answers, bank, prior_mu=0.0, prior_sd=1.5):
    """answers: [(case_id, y)]；返回 (theta, sd)"""
    for cid, y in answers:
        it = bank[cid]
        b = it["b"]
        for _ in range(40):
            p = sigmoid(theta - b)
            g = (y - p) - (theta - prior_mu) / (prior_sd ** 2)
            h = -p * (1 - p) - 1.0 / (prior_sd ** 2)
            step = -g / h
            theta += step
            if abs(step) < 1e-7:
                break
    # 末步信息量 -> 后验标准差
    info = 1.0 / (prior_sd ** 2)
    for cid, _ in answers:
        p = sigmoid(theta - bank[cid]["b"])
        info += p * (1 - p)
    return theta, math.sqrt(1.0 / info)


def predict_q(theta, bank):
    return sum(sigmoid(theta - it["b"]) for it in bank.values()) / len(bank)


def select_item(bank, asked, theta, beta=0.0):
    mean_cost = sum(it["cost"] for it in bank.values()) / len(bank)
    best, best_score = None, -1e18
    for cid, it in bank.items():
        if cid in asked or it["p"] <= 0 or it["p"] >= 1:
            continue
        p = sigmoid(theta - it["b"])
        info = p * (1 - p)
        cost = max(0.5, it["cost"] / mean_cost)
        score = info / (cost ** beta)
        if score > best_score:
            best, best_score = cid, score
    return best or next((c for c in bank if c not in asked), None)


def run_cat(case_scores, bank, k=6, stop_sd=None, beta=0.0,
            prior_mu=0.0, prior_sd=1.5):
    """case_scores: case_id -> y（本次可用得分）；按难度自适应选题。"""
    theta, asked, answers = prior_mu, set(), []
    used = 0
    while used < k:
        cid = select_item(bank, asked, theta, beta)
        if cid is None or cid not in case_scores:
            # 该轮缺失：挑下一个有分数的题
            alt = [c for c in case_scores if c not in asked]
            if not alt:
                break
            cid = alt[0]
        asked.add(cid)
        answers.append((cid, case_scores[cid]))
        used += 1
        # posterior 每次从先验重新累积全部作答，不能在上一次 theta 上重复叠加
        theta, sd = posterior(prior_mu, answers, bank, prior_mu, prior_sd)
        if stop_sd and sd <= stop_sd:
            break
    theta, sd = posterior(prior_mu, answers, bank, prior_mu, prior_sd)
    return predict_q(theta, bank), used, sd


def estimate_classical(answers, bank, pbar):
    """经典测量口径：y_i ≈ Q + (p_i - pbar)，故 Q̂ = mean(y_i - (p_i - pbar))。
    直接估计「全题库期望正确率」，与全量实测 Q 同尺度。"""
    vals = [y - (bank[cid]["p"] - pbar) for cid, y in answers]
    return max(0.0, min(1.0, sum(vals) / len(vals))) if vals else pbar


def select_classical(bank, asked, qhat, beta=0.0):
    """选通过率最接近当前能力估计的题（等价于最大信息量），并按提示长度打折。"""
    target = max(0.05, min(0.95, qhat))
    mean_cost = sum(it["cost"] for it in bank.values()) / len(bank)
    best, best_score = None, -1e18
    for cid, it in bank.items():
        if cid in asked:
            continue
        info = 1.0 / (0.10 + abs(it["p"] - target))
        score = info / (max(0.5, it["cost"] / mean_cost) ** beta)
        if score > best_score:
            best, best_score = cid, score
    return best


def run_cat_classical(case_scores, bank, k=6, stop_sd=None, beta=0.0,
                      prior_mu=None, prior_sd=None):
    pbar = sum(it["p"] for it in bank.values()) / len(bank)
    qhat, asked, answers = pbar, set(), []
    used = 0
    while used < k:
        cid = select_classical(bank, asked, qhat, beta)
        if cid is None or cid not in case_scores:
            alt = [c for c in case_scores if c not in asked]
            if not alt:
                break
            cid = alt[0]
        asked.add(cid)
        answers.append((cid, case_scores[cid]))
        used += 1
        qhat = estimate_classical(answers, bank, pbar)
    return qhat, used, 0.0


def run_baseline(case_scores, bank, k=6, mode="random", beta=0.0):
    ids = [c for c in case_scores]
    if mode == "easy":
        ids.sort(key=lambda c: -bank[c]["p"])
    elif mode == "hard":
        ids.sort(key=lambda c: bank[c]["p"])
    else:
        ids.sort(key=lambda c: (bank[c]["id"] if "id" in bank[c] else c))
    picked = ids[:k]
    return sum(case_scores[c] for c in picked) / len(picked), len(picked), 0.0


# ---------- 回放 ----------
def replay(cfg, cases, data, truth):
    k, stop_sd, beta = cfg["k"], cfg["stop_sd"], cfg["beta"]
    method = cfg.get("method", "irt")
    errs, calls, by_ab = [], [], defaultdict(list)
    for (ab, mid), cs in sorted(data.items()):
        bank = fit_bank(ab, cases[ab], data, exclude=mid)
        qtrue = truth[(ab, mid)]
        for rnd in range(3):
            scores = {cid: ys[rnd] for cid, ys in cs.items() if rnd < len(ys)}
            if not scores:
                continue
            if method == "classical":
                qhat, used, _ = run_cat_classical(scores, bank, k, stop_sd, beta)
            else:
                qhat, used, _ = run_cat(scores, bank, k, stop_sd, beta,
                                        cfg["prior_mu"], cfg["prior_sd"])
            err = abs(qhat - qtrue)
            errs.append(err)
            by_ab[ab].append(err)
            calls.append(used)
    return {"mae": sum(errs) / len(errs),
            "rmse": math.sqrt(sum(e * e for e in errs) / len(errs)),
            "p90": sorted(errs)[int(len(errs) * 0.9)],
            "calls": sum(calls) / len(calls),
            "by_ab": {k2: sum(v) / len(v) for k2, v in by_ab.items()}}


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "replay"
    data = load_responses()
    cases = load_cases()
    truth = ground_truth(data)
    if cmd == "calibrate":
        bank = {ab: fit_bank(ab, cases[ab], data) for ab in ABILITIES}
        OUT.write_text(json.dumps(bank, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已写入 {OUT}")
        for ab in ABILITIES:
            ps = sorted(v["p"] for v in bank[ab].values())
            print(f"  {ab}: n={len(ps)} 通过率 {ps[0]:.2f}~{ps[-1]:.2f}")
        return
    if cmd != "replay":
        raise SystemExit(f"未知命令 {cmd}")

    # 基线：全量 20/30 题一次测完（每轮），作为“无 token 限制”参照
    cfg = {"k": 99, "stop_sd": None, "beta": 0.0, "prior_mu": 0.0, "prior_sd": 1.5}
    base = replay(cfg, cases, data, truth)
    print(f"全量基线（约 20~30 题）: MAE={base['mae']:.4f} RMSE={base['rmse']:.4f}")

    results = []
    for method in ("classical", "irt"):
        for k in (2, 3, 4, 5, 6, 8, 10):
            for beta in (0.0, 0.5, 1.0):
                c = {"method": method, "k": k, "stop_sd": None, "beta": beta,
                     "prior_mu": 0.0, "prior_sd": 1.5}
                r = replay(c, cases, data, truth)
                results.append({**c, **r})
    results.sort(key=lambda r: (r["mae"], r["calls"]))
    print("\n按 MAE 最优的前 15 组配置：")
    print(" k  stop_sd  beta   MAE    RMSE   P90    calls")
    for r in results[:15]:
        print(f"{r['k']:2d}  {str(r['stop_sd']):>7s}  {r['beta']:4.1f}  "
              f"{r['mae']:.4f} {r['rmse']:.4f} {r['p90']:.4f} {r['calls']:5.2f}")
    print("\n按请求数最少（MAE ≤ 0.10）的前 15 组配置：")
    ok = [r for r in results if r["mae"] <= 0.10]
    ok.sort(key=lambda r: (r["calls"], r["mae"]))
    for r in ok[:15]:
        print(f"k={r['k']:2d} stop={str(r['stop_sd']):>5s} beta={r['beta']:.1f} "
              f"MAE={r['mae']:.4f} calls={r['calls']:.2f} "
              f"by_ab={ {a: round(v,3) for a,v in r['by_ab'].items()} }")
    (HERE / "dev_sweep.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
