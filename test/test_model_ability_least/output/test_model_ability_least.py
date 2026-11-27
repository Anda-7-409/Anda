# -*- coding: utf-8 -*-
"""轻量化模型能力与能力水平测试。

目标：用最少的请求 / token 得到尽可能准确的能力数据。
策略（按成本从低到高）：
  1. 命中已有实测数据 -> 直接复用，零 token；
  2. 无实测数据 -> 自适应测试：按已校准题库的难度选最能区分当前能力的题，
     经典难度修正估计量直接给出「全题库期望正确率」，默认 4 题/能力（参考口径）。
  3. validate 命令用 raw.csv 离线回放证明精度（开发期全量数据无限使用）。

用法：
  python test/test_model_ability_least/output/test_model_ability_least.py validate
  python test/test_model_ability_least/output/test_model_ability_least.py measure --model all
  python test/test_model_ability_least/output/test_model_ability_least.py measure --model Qwen/Qwen3-8B --abilities chat,tool_use
  python test/test_model_ability_least/output/test_model_ability_least.py measure --model <新模型> --fresh
  python test/test_model_ability_least/output/test_model_ability_least.py calibrate
"""
from __future__ import annotations

import argparse
import ast
import csv
import json
import math
import os
import statistics as st
import sys
import time
from collections import defaultdict
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
TEST_DIR = HERE.parent.parent
ROOT = TEST_DIR.parent
BANK_FILE = HERE / "item_bank.json"
RAW_CSV = ROOT / "test" / "results" / "raw.csv"
CASES_DIR = ROOT / "test" / "cases"
MODELS_JSON = ROOT / "AI" / "models.json"
PROMPT_JSON = ROOT / "AI" / "prompt.json"
AGENT_PY = ROOT / "Backend" / "service" / "agent_service.py"
ENV_FILE = ROOT / ".env"
ABILITIES = ("chat", "tool_use", "code", "reasoning")

# 定位为「给用户参考」：默认 4 题/能力，时间与 token 约为 8 题版的一半，
# 留一回放 MAE 0.114（约 1.1 个等级分）。需要更准可用 --k 8 / --k 10。
K_DEFAULT = 4
BETA = 1.0
CACHE_MIN = 30  # 少于该样本数不复用，改走自适应

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

sys.path.insert(0, str(TEST_DIR))
from judge import judge_case  # noqa: E402  与实验一完全相同的判分器


# ---------- 基础工具 ----------
def logit(p: float) -> float:
    p = min(1 - 1e-6, max(1e-6, p))
    return math.log(p / (1 - p))


def sigmoid(x: float) -> float:
    x = max(-30.0, min(30.0, x))
    return 1.0 / (1.0 + math.exp(-x))


def load_json(path: Path):
    return json.loads(path.read_text("utf-8"))


def load_env():
    if not ENV_FILE.exists():
        return
    for line in ENV_FILE.read_text("utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def load_cases() -> dict:
    return {ab: load_json(CASES_DIR / f"{ab}.json") for ab in ABILITIES}


def load_bank() -> dict:
    if not BANK_FILE.exists():
        raise SystemExit(f"缺少题库 {BANK_FILE}，请先运行 calibrate")
    return load_json(BANK_FILE)


def load_registry() -> dict:
    return {m["model_id"]: m for m in load_json(MODELS_JSON)["models"]}


def grade(q: float) -> str:
    level = q * 10
    if level >= 8.5:
        return "强"
    if level >= 6.0:
        return "可用"
    if level >= 3.0:
        return "弱"
    return "不具备"


# ---------- 题库校准（开发期使用全量实测数据） ----------
def fit_bank(ab: str, cases: list, data: dict, exclude: str | None = None) -> dict:
    """1PL IRT 交替 Newton 校准难度 b；p 为经验通过率，用于经典估计。"""
    models = [mid for (a, mid), cs in data.items() if a == ab and mid != exclude and cs]
    if len(models) < 2:
        return _empirical_bank(ab, cases, data, exclude)
    obs = []
    for mi, mid in enumerate(models):
        for cid, ys in data[(ab, mid)].items():
            obs.append((mi, cid, sum(ys) / len(ys)))
    ids = [c["id"] for c in cases]
    idx = {cid: i for i, cid in enumerate(ids)}
    by_item, by_model = defaultdict(list), defaultdict(list)
    for mi, cid, y in obs:
        if cid not in idx:
            continue
        by_item[idx[cid]].append((mi, y))
        by_model[mi].append((idx[cid], y))

    theta = [0.0] * len(models)
    b = [0.0] * len(ids)
    for ii in range(len(ids)):
        ys = [y for _, y in by_item[ii]]
        b[ii] = max(-4.0, min(4.0, -logit(sum(ys) / len(ys)))) if ys else 0.0
    for _ in range(30):
        for ii in range(len(ids)):
            pairs = by_item[ii]
            if not pairs:
                continue
            for _ in range(20):
                ps = [sigmoid(theta[mi] - b[ii]) for mi, _ in pairs]
                g = sum(p - y for p, (_, y) in zip(ps, pairs)) + b[ii] / 4.0
                h = -sum(p * (1 - p) for p in ps) - 0.25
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
                h = -sum(p * (1 - p) for p in ps) - 0.25
                step = -g / h
                theta[mi] = max(-5.0, min(5.0, theta[mi] + step))
                if abs(step) < 1e-7:
                    break
        shift = sum(theta) / len(theta)  # theta/b 整体平移不可辨识，显式居中
        theta, b = [t - shift for t in theta], [x + shift for x in b]
    out = {}
    for c in cases:
        ii = idx[c["id"]]
        ys = [y for _, y in by_item[ii]]
        out[c["id"]] = {"b": round(b[ii], 4),
                        "p": round(sum(ys) / len(ys), 4) if ys else 0.5,
                        "cost": len(c["utterance"])}
    return out


def _empirical_bank(ab, cases, data, exclude):
    out = {}
    for c in cases:
        ys = []
        for (a, mid), cs in data.items():
            if a == ab and mid != exclude and c["id"] in cs:
                ys.extend(cs[c["id"]])
        p = sum(ys) / len(ys) if ys else 0.5
        out[c["id"]] = {"b": round(-logit(p), 4), "p": round(p, 4),
                        "cost": len(c["utterance"])}
    return out


def do_calibrate():
    data = load_raw()
    cases = load_cases()
    bank = {ab: fit_bank(ab, cases[ab], data) for ab in ABILITIES}
    BANK_FILE.write_text(json.dumps(bank, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"题库已写入 {BANK_FILE}")
    for ab in ABILITIES:
        ps = sorted(v["p"] for v in bank[ab].values())
        print(f"  {ab}: {len(ps)} 题，通过率 {ps[0]:.2f}~{ps[-1]:.2f}")


# ---------- 自适应估计（与回放寻优脚本同口径） ----------
def estimate(answers: list, bank: dict, pbar: float) -> float:
    """y_i ≈ Q + (p_i - pbar)  =>  Q̂ = mean(y_i - (p_i - pbar))。"""
    if not answers:
        return pbar
    return max(0.0, min(1.0,
                        sum(y - (bank[cid]["p"] - pbar) for cid, y in answers) / len(answers)))


def select_item(bank: dict, asked: set, qhat: float, beta: float = BETA):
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


def standard_error(answers: list, bank: dict, pbar: float) -> float:
    if len(answers) < 2:
        return 0.15
    vals = [y - (bank[cid]["p"] - pbar) for cid, y in answers]
    return max(0.05, st.stdev(vals) / math.sqrt(len(vals)))


# ---------- 已有数据复用 ----------
def load_raw() -> dict:
    """(ability, model_id) -> case_id -> [score, ...]"""
    data = defaultdict(lambda: defaultdict(list))
    if not RAW_CSV.exists():
        return data
    with RAW_CSV.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            data[(row["ability"], row["model_id"])][row["case_id"]].append(float(row["score"]))
    return data


def cached_result(ab: str, mid: str, data: dict) -> dict | None:
    cs = data.get((ab, mid)) or {}
    ys = [y for vals in cs.values() for y in vals]
    if len(ys) < CACHE_MIN:
        return None
    q = sum(ys) / len(ys)
    se = st.stdev(ys) / math.sqrt(len(ys)) if len(ys) > 1 else 0.15
    return {"q": round(q, 4), "level": round(q * 10, 2), "grade": grade(q),
            "se": round(se, 4), "ci": [round(max(0.0, q - 1.96 * se), 4),
                                      round(min(1.0, q + 1.96 * se), 4)],
            "source": "cached", "requests": 0, "tokens_in": 0, "tokens_out": 0,
            "samples": len(ys)}


# ---------- 实网请求 ----------
def parse_fc_tools() -> list:
    """AST 解析 14 个工具描述，兼容单引号与三引号写法。"""
    tree = ast.parse(AGENT_PY.read_text("utf-8"))
    tools = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        t = node.targets[0]
        if not (isinstance(t, ast.Subscript) and isinstance(t.value, ast.Attribute)
                and t.value.attr == "TOOLS"):
            continue
        try:
            name = ast.literal_eval(t.slice)
        except Exception:
            continue
        if isinstance(node.value, ast.Dict):
            for k, v in zip(node.value.keys, node.value.values):
                if isinstance(k, ast.Constant) and k.value == "desc":
                    try:
                        tools[name] = ast.literal_eval(v)
                    except Exception:
                        pass
    if len(tools) != 14:
        print(f"[警告] 工具描述解析到 {len(tools)}/14 个，tool_use 结果可能受影响")
    return [{"type": "function", "function": {
        "name": n, "description": d,
        "parameters": {"type": "object", "properties": {
            "task": {"type": "string", "description":
                     "要执行的任务描述，需包含所有必要细节（课程名/时间/地点/查询内容等）"}},
            "required": ["task"]}}}
        for n, d in tools.items()]


def call_model(model: dict, messages: list, tools) -> dict:
    key_env = model.get("api_key_env")
    headers = {"Authorization": f"Bearer {os.environ[key_env]}"} if key_env and os.environ.get(key_env) else {}
    prompt_chars = len(json.dumps(messages, ensure_ascii=False)) + len(json.dumps(tools or [], ensure_ascii=False))
    payload = {"model": model["model_name"], "messages": messages,
               **model.get("extra_body", {})}
    if tools:
        payload["tools"] = tools
    for attempt in range(2):
        try:
            r = httpx.post(model["endpoint"], headers=headers, json=payload,
                           timeout=model.get("timeout", 60))
            if r.status_code >= 400:
                etype = "429" if r.status_code == 429 else f"http_{r.status_code}"
                if r.status_code == 429:
                    return {"ok": False, "error": etype, "tokens_in": 0, "tokens_out": 0}
                if attempt == 0:
                    continue
                return {"ok": False, "error": etype, "tokens_in": 0, "tokens_out": 0}
            data = r.json()
            msg = data["choices"][0]["message"]
            usage = data.get("usage") or {}
            tin = usage.get("prompt_tokens") or int(prompt_chars / 2)
            tout = usage.get("completion_tokens") or int(len(msg.get("content") or "") / 2)
            if not (msg.get("content") or "").strip() and not msg.get("tool_calls"):
                return {"ok": False, "error": "empty", "tokens_in": tin, "tokens_out": tout}
            return {"ok": True, "message": msg, "tokens_in": tin, "tokens_out": tout}
        except Exception as e:
            if attempt == 0:
                continue
            return {"ok": False, "error": str(e)[:120], "tokens_in": 0, "tokens_out": 0}
    return {"ok": False, "error": "unknown", "tokens_in": 0, "tokens_out": 0}


def run_adaptive(ab: str, model: dict, k: int, bank: dict, cases: list,
                 tools, sys_fc: str) -> dict:
    by_id = {c["id"]: c for c in cases}
    pbar = sum(it["p"] for it in bank.values()) / len(bank)
    qhat, asked, answers = pbar, set(), []
    tin_total = tout_total = 0
    failed = 0
    details = []
    for _ in range(k):
        cid = select_item(bank, asked, qhat)
        if cid is None or cid not in by_id:
            break
        asked.add(cid)
        case = by_id[cid]
        messages = ([{"role": "system", "content": sys_fc}] if ab == "tool_use" else [])
        messages.append({"role": "user", "content": case["utterance"]})
        res = call_model(model, messages, tools if ab == "tool_use" else None)
        tin_total += res["tokens_in"]
        tout_total += res["tokens_out"]
        if res["ok"]:
            msg = res["message"]
            state = {"content": msg.get("content") or "",
                     "tool_calls": [{"name": (tc.get("function") or {}).get("name", ""),
                                     "arguments": (tc.get("function") or {}).get("arguments", "")}
                                    for tc in msg.get("tool_calls") or []]}
            score, judged, detail = judge_case(ab, case, state)
        else:
            score, judged, detail = 0.0, False, res["error"]
            failed += 1
        answers.append((cid, score))
        qhat = estimate(answers, bank, pbar)
        details.append({"case_id": cid, "score": round(score, 3),
                        "judged": judged, "detail": detail[:100],
                        "p": bank[cid]["p"], "running_q": round(qhat, 4)})
    if failed == len(answers):
        return {"error": "全部请求失败（网络/鉴权/限流），未得到有效能力数据",
                "source": "adaptive", "requests": len(answers), "failed": failed,
                "tokens_in": tin_total, "tokens_out": tout_total, "details": details}
    se = standard_error(answers, bank, pbar)
    return {"q": round(qhat, 4), "level": round(qhat * 10, 2), "grade": grade(qhat),
            "se": round(se, 4), "ci": [round(max(0.0, qhat - 1.96 * se), 4),
                                      round(min(1.0, qhat + 1.96 * se), 4)],
            "source": "adaptive", "requests": len(answers), "failed": failed,
            "tokens_in": tin_total, "tokens_out": tout_total,
            "samples": len(answers), "details": details}


# ---------- 离线验证 ----------
def do_validate():
    data = load_raw()
    cases = load_cases()
    truth = {(ab, mid): sum(y for vals in cs.values() for y in vals) /
             sum(len(v) for v in cs.values())
             for (ab, mid), cs in data.items()}
    per_cfg = []
    for k in (4, 6, 8, 10):
        errs = []
        for (ab, mid), cs in sorted(data.items()):
            bank = fit_bank(ab, cases[ab], data, exclude=mid)
            pbar = sum(it["p"] for it in bank.values()) / len(bank)
            for rnd in range(3):
                scores = {cid: ys[rnd] for cid, ys in cs.items() if rnd < len(ys)}
                if not scores:
                    continue
                qhat, asked, answers = pbar, set(), []
                for _ in range(k):
                    cid = select_item(bank, asked, qhat)
                    if cid is None or cid not in scores:
                        alt = [c for c in scores if c not in asked]
                        if not alt:
                            break
                        cid = alt[0]
                    asked.add(cid)
                    answers.append((cid, scores[cid]))
                    qhat = estimate(answers, bank, pbar)
                errs.append(abs(qhat - truth[(ab, mid)]))
        per_cfg.append({"k": k, "requests": k, "mae": round(st.mean(errs), 4),
                        "rmse": round(math.sqrt(sum(e * e for e in errs) / len(errs)), 4),
                        "p90": round(sorted(errs)[int(len(errs) * 0.9)], 4),
                        "n": len(errs)})
    # 复用数据：用前两轮估计、第三轮作独立参照
    cache_errs = []
    for (ab, mid), cs in data.items():
        train = [y for vals in cs.values() for y in vals[:2]]
        test = [y for vals in cs.values() for y in vals[2:]]
        if train and test:
            cache_errs.append(abs(sum(train) / len(train) - sum(test) / len(test)))
    report = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": str(RAW_CSV.relative_to(ROOT)).replace("\\", "/"),
        "note": "自适应回放使用留一模型校准题库；真值为全部轮次实测期望正确率 Q。",
        "adaptive": per_cfg,
        "cached": {"samples": len(cache_errs),
                   "mae": round(st.mean(cache_errs), 4),
                   "rmse": round(math.sqrt(sum(e * e for e in cache_errs) / len(cache_errs)), 4)},
        "full_test_cost": {"requests_per_ability": {"chat": 20, "tool_use": 30,
                                                    "code": 20, "reasoning": 20},
                           "rounds": 3, "total_requests": 270},
    }
    out = HERE / "validation.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"自适应回放（留一模型校准，真值=全量实测 Q）：")
    print("  题数/能力   MAE     RMSE    P90")
    for r in per_cfg:
        print(f"     {r['k']:2d}      {r['mae']:.4f}  {r['rmse']:.4f}  {r['p90']:.4f}")
    c = report["cached"]
    print(f"复用数据（前两轮 -> 第三轮）：MAE={c['mae']:.4f} RMSE={c['rmse']:.4f}")
    print(f"全量测试成本：270 次请求；默认自适应：{K_DEFAULT * 4} 次请求；命中缓存：0 次")
    print(f"已写入 {out}")


# ---------- 主流程 ----------
def do_measure(args):
    load_env()
    registry = load_registry()
    bank = load_bank()
    cases = load_cases()
    data = load_raw()
    tools = parse_fc_tools() if tools_needed(args.abilities, registry) else None
    sys_fc = ""
    if tools:
        try:
            sys_fc = load_json(PROMPT_JSON)["orchestrator"]["sys_fc"]
        except Exception:
            print("[警告] 读取 sys_fc 失败")
    wanted = [m.strip() for m in args.model.split(",") if m.strip()]
    if wanted == ["all"]:
        wanted = list(registry)
    models = []
    for mid in wanted:
        if mid not in registry:
            print(f"[跳过] 未注册模型 {mid}")
            continue
        models.append(registry[mid])

    results, t_in, t_out, reqs = {}, 0, 0, 0
    for model in models:
        mid = model["model_id"]
        results[mid] = {}
        for ab in args.abilities:
            if args.abilities == list(ABILITIES) and model["ability_weights"].get(ab, 0) <= 0:
                results[mid][ab] = {"skipped": "权重为 0"}
                continue
            cached = None if args.fresh else cached_result(ab, mid, data)
            if cached is not None:
                results[mid][ab] = cached
                print(f"[{mid}|{ab}] 复用实测数据：Q={cached['q']:.3f}，0 请求")
                continue
            key_env = model.get("api_key_env")
            if key_env and not os.environ.get(key_env):
                results[mid][ab] = {"skipped": f"未配置 {key_env}"}
                print(f"[{mid}|{ab}] 跳过：未配置 {key_env}")
                continue
            if args.max_requests and reqs >= args.max_requests:
                results[mid][ab] = {"skipped": "达到 --max-requests 预算"}
                continue
            r = run_adaptive(ab, model, args.k, bank[ab], cases[ab], tools, sys_fc)
            results[mid][ab] = r
            t_in += r["tokens_in"]
            t_out += r["tokens_out"]
            reqs += r["requests"]
            if "error" in r:
                print(f"[{mid}|{ab}] 失败：{r['error']}（{r['requests']} 请求）")
            else:
                print(f"[{mid}|{ab}] 自适应：Q={r['q']:.3f} 等级={r['level']:.1f} "
                      f"95%CI={r['ci']} {r['requests']} 请求 "
                      f"token={r['tokens_in']}+{r['tokens_out']}")
    report = {"generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
              "config": {"k": args.k, "beta": BETA, "cache_min": CACHE_MIN,
                         "fresh": args.fresh},
              "totals": {"requests": reqs, "tokens_in": t_in, "tokens_out": t_out},
              "models": results}
    out = Path(args.out) if args.out else HERE / "results.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"合计 {reqs} 次请求，token 输入 {t_in} / 输出 {t_out}；已写入 {out}")


def tools_needed(abilities, registry):
    if "tool_use" not in abilities:
        return False
    return True


def main():
    ap = argparse.ArgumentParser(description="轻量化模型能力测试（最小 token）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("validate", help="离线回放验证精度，零 token")
    sub.add_parser("calibrate", help="从 raw.csv 重新校准题库，零 token")
    m = sub.add_parser("measure", help="测量模型能力（优先复用实测数据）")
    m.add_argument("--model", required=True, help="model_id，逗号分隔，或 all")
    m.add_argument("--abilities", default=",".join(ABILITIES),
                   help="逗号分隔，默认 chat,tool_use,code,reasoning")
    m.add_argument("--k", type=int, default=K_DEFAULT, help="自适应题数/能力，默认 4")
    m.add_argument("--max-requests", type=int, default=0,
                   help="全局请求预算，0 表示不限")
    m.add_argument("--fresh", action="store_true", help="忽略已有实测数据，强制重新测")
    m.add_argument("--out", default="", help="结果 JSON 路径")
    args = ap.parse_args()
    if args.cmd == "validate":
        do_validate()
    elif args.cmd == "calibrate":
        do_calibrate()
    else:
        args.abilities = [a.strip() for a in args.abilities.split(",") if a.strip()]
        do_measure(args)


if __name__ == "__main__":
    main()
