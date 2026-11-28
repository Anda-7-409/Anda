# -*- coding: utf-8 -*-
"""轻量化模型能力测试（最终版）。

用途：给「添加模型」弹窗提供能力权重参考值。优先复用已有实测数据；
无数据时对每个选中能力发 4 次自适应请求，用已校准题库的难度修正估计量
算出期望正确率 Q，再换算为 0~10 的能力权重。

既有 CLI：
    python Backend/test/test_model_ability.py \
        --endpoint https://api.example.com/v1/chat/completions \
        --model-name Qwen/Qwen3-8B --api-key-env SILICONFLOW_API_KEY \
        --abilities chat,tool_use,code,reasoning

也可作为模块调用：stream_test(model, abilities) 逐条 yield 进度事件，最后一条为 done。

成本参考：4 次请求/能力，单能力约 1~2 分钟；tool_use 因工具 schema 较大，
token 消耗明显高于其他能力。结果仅作填写参考，不会自动保存配置。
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
from typing import Callable, Iterator

import httpx

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
TEST_DIR = ROOT / "test"
BANK_FILE = TEST_DIR / "test_model_ability_least" / "output" / "item_bank.json"
RAW_CSV = TEST_DIR / "results" / "raw.csv"
CASES_DIR = TEST_DIR / "cases"
PROMPT_JSON = ROOT / "AI" / "prompt.json"
AGENT_PY = ROOT / "Backend" / "service" / "agent_service.py"
ENV_FILE = ROOT / ".env"

ABILITIES = ("chat", "tool_use", "code", "reasoning")
ABILITY_LABELS = {"chat": "日常对话", "tool_use": "工具调用",
                  "code": "代码生成", "reasoning": "逻辑推理"}
K_PER_ABILITY = 4  # 参考口径：全量回放 MAE 0.114（约 1.1 个等级分）
BETA = 1.0
CACHE_MIN = 30

sys.path.insert(0, str(TEST_DIR))
from judge import judge_case  # noqa: E402


# ---------- 基础 ----------
def _load_env() -> None:
    if not ENV_FILE.exists():
        return
    for line in ENV_FILE.read_text("utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _json(path: Path):
    return json.loads(path.read_text("utf-8"))


def _estimate(answers: list, bank: dict, pbar: float) -> float:
    if not answers:
        return pbar
    vals = [y - (bank[cid]["p"] - pbar) for cid, y in answers]
    return max(0.0, min(1.0, sum(vals) / len(vals)))


def _select(bank: dict, asked: set, qhat: float) -> str | None:
    target = max(0.05, min(0.95, qhat))
    mean_cost = sum(it["cost"] for it in bank.values()) / len(bank)
    best, best_score = None, -1e18
    for cid, it in bank.items():
        if cid in asked:
            continue
        info = 1.0 / (0.10 + abs(it["p"] - target))
        score = info / (max(0.5, it["cost"] / mean_cost) ** BETA)
        if score > best_score:
            best, best_score = cid, score
    return best


# ---------- 工具调用所需上下文 ----------
def _fc_tools() -> list:
    """AST 解析工具描述，兼容单行与三引号写法。"""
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
    return [{"type": "function", "function": {
        "name": n, "description": d,
        "parameters": {"type": "object", "properties": {
            "task": {"type": "string", "description":
                     "要执行的任务描述，需包含所有必要细节（课程名/时间/地点/查询内容等）"}},
            "required": ["task"]}}}
        for n, d in tools.items()]


def _call(model: dict, messages: list, tools) -> dict:
    headers = {}
    if model.get("api_key"):
        headers["Authorization"] = "Bearer " + model["api_key"]
    payload = {"model": model["model_name"], "messages": messages,
               **model.get("extra_body", {})}
    if tools:
        payload["tools"] = tools
    for attempt in range(2):
        try:
            r = httpx.post(model["endpoint"], headers=headers, json=payload,
                           timeout=model.get("timeout", 90))
            if r.status_code >= 400:
                if r.status_code == 429 or attempt:
                    return {"ok": False, "error": f"HTTP {r.status_code}"}
                continue
            data = r.json()
            msg = data["choices"][0]["message"]
            if not (msg.get("content") or "").strip() and not msg.get("tool_calls"):
                return {"ok": False, "error": "空响应"}
            return {"ok": True, "message": msg}
        except Exception as exc:  # noqa: BLE001
            if attempt == 0:
                continue
            return {"ok": False, "error": str(exc)[:120]}
    return {"ok": False, "error": "请求失败"}


# ---------- 已有数据复用 ----------
def _cached(ab: str, model_id: str, data: dict) -> float | None:
    cs = data.get((ab, model_id)) or {}
    ys = [y for vals in cs.values() for y in vals]
    if len(ys) < CACHE_MIN:
        return None
    return sum(ys) / len(ys)


def _load_raw() -> dict:
    data = defaultdict(lambda: defaultdict(list))
    if not RAW_CSV.exists():
        return data
    with RAW_CSV.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            data[(row["ability"], row["model_id"])][row["case_id"]].append(float(row["score"]))
    return data


# ---------- 主流程：逐条 yield 进度事件 ----------
def stream_test(model: dict, abilities: list[str], full: bool = False) -> Iterator[dict]:
    """model 需含 endpoint / model_name；api_key 可直接给或用 api_key_env。

    full=True 时按原始能力实验跑完整个题库（每能力 20~30 题），耗时与 Token
    消耗明显增加；默认仍走 4 题自适应轻量测试。
    """
    bank = _json(BANK_FILE)
    cases = {ab: _json(CASES_DIR / f"{ab}.json") for ab in ABILITIES}
    raw = _load_raw()
    yield {"type": "start",
           "message": ("全量测试开始，将逐题跑完整个题库，请耐心等待…"
                       if full else "能力测试开始，正在准备题库…")}
    tools = _fc_tools() if "tool_use" in abilities else None
    sys_fc = ""
    if tools:
        try:
            sys_fc = _json(PROMPT_JSON)["orchestrator"]["sys_fc"]
        except Exception:
            pass

    weights, results = {}, {}
    for ab in abilities:
        if ab not in ABILITIES:
            yield {"type": "error", "ability": ab, "message": f"暂不支持能力 {ab}"}
            continue
        label = ABILITY_LABELS[ab]
        yield {"type": "ability_start", "ability": ab,
               "message": f"正在测试：{label}（{ab}）…"}
        cached = None if full else _cached(ab, str(model.get("model_id") or ""), raw)
        if cached is not None:
            q = cached
            results[ab] = {"q": round(q, 4), "source": "cached"}
            weights[ab] = round(q * 10, 1)
            yield {"type": "ability_done", "ability": ab, "q": round(q, 4),
                   "weight": weights[ab], "source": "cached",
                   "message": f"{label}：命中已有实测数据，权重 {weights[ab]}"}
            continue

        if not model.get("api_key") and model.get("api_key_env"):
            _load_env()
            model["api_key"] = os.environ.get(model["api_key_env"], "")
        if model.get("api_key_env") and not model.get("api_key"):
            yield {"type": "error", "ability": ab,
                   "message": f"未配置 {model['api_key_env']}，跳过 {label}"}
            continue

        if full:
            # 全量回放：不抽样、不复用缓存，逐题跑完原始实验题库
            case_list = cases[ab]
            total = len(case_list)
            scores, failed = [], 0
            for i, case in enumerate(case_list, 1):
                yield {"type": "item", "ability": ab, "index": i, "total": total,
                       "message": f"正在测试：{label}（全量第 {i}/{total} 题）…"}
                messages = ([{"role": "system", "content": sys_fc}]
                            if ab == "tool_use" else [])
                messages.append({"role": "user", "content": case["utterance"]})
                res = _call(model, messages, tools if ab == "tool_use" else None)
                if res["ok"]:
                    msg = res["message"]
                    state = {"content": msg.get("content") or "",
                             "tool_calls": [{"name": (tc.get("function") or {}).get("name", ""),
                                             "arguments": (tc.get("function") or {}).get("arguments", "")}
                                            for tc in msg.get("tool_calls") or []]}
                    score, _, _ = judge_case(ab, case, state)
                else:
                    score, failed = 0.0, failed + 1
                scores.append(score)
            if failed == len(scores):
                yield {"type": "error", "ability": ab,
                       "message": f"{label} 请求全部失败（网络/鉴权/限流），未得到权重"}
                continue
            q = sum(scores) / len(scores)
            weights[ab] = round(q * 10, 1)
            results[ab] = {"q": round(q, 4), "source": "full",
                           "requests": len(scores), "failed": failed}
            yield {"type": "ability_done", "ability": ab, "q": round(q, 4),
                   "weight": weights[ab], "source": "full",
                   "message": f"{label}：全量测试权重 {weights[ab]}（{len(scores)} 次请求）"}
            continue

        b = bank[ab]
        pbar = sum(it["p"] for it in b.values()) / len(b)
        by_id = {c["id"]: c for c in cases[ab]}
        qhat, asked, answers, failed = pbar, set(), [], 0
        for i in range(K_PER_ABILITY):
            yield {"type": "item", "ability": ab, "index": i + 1, "total": K_PER_ABILITY,
                   "message": f"正在测试：{label}（第 {i + 1}/{K_PER_ABILITY} 题）…"}
            cid = _select(b, asked, qhat)
            if cid is None or cid not in by_id:
                break
            asked.add(cid)
            case = by_id[cid]
            messages = ([{"role": "system", "content": sys_fc}]
                        if ab == "tool_use" else [])
            messages.append({"role": "user", "content": case["utterance"]})
            res = _call(model, messages, tools if ab == "tool_use" else None)
            if res["ok"]:
                msg = res["message"]
                state = {"content": msg.get("content") or "",
                         "tool_calls": [{"name": (tc.get("function") or {}).get("name", ""),
                                         "arguments": (tc.get("function") or {}).get("arguments", "")}
                                        for tc in msg.get("tool_calls") or []]}
                score, _, _ = judge_case(ab, case, state)
            else:
                score, failed = 0.0, failed + 1
            answers.append((cid, score))
            qhat = _estimate(answers, b, pbar)
        if failed == len(answers):
            yield {"type": "error", "ability": ab,
                   "message": f"{label} 请求全部失败（网络/鉴权/限流），未得到权重"}
            continue
        weights[ab] = round(qhat * 10, 1)
        results[ab] = {"q": round(qhat, 4), "source": "adaptive",
                       "requests": len(answers), "failed": failed}
        yield {"type": "ability_done", "ability": ab, "q": round(qhat, 4),
               "weight": weights[ab], "source": "adaptive",
               "message": f"{label}：测得权重 {weights[ab]}（{len(answers)} 次请求）"}

    if not weights:
        yield {"type": "done", "weights": {}, "results": results,
               "message": "测试完成，但没有得到有效结果"}
        return
    text = ",".join(f"{ab}:{weights[ab]}" for ab in abilities if ab in weights)
    yield {"type": "done", "weights": weights, "results": results, "text": text,
           "message": f"测试完成：{text}"}


def run_test(model: dict, abilities: list[str],
             progress: Callable[[dict], None] | None = None, full: bool = False) -> dict:
    """同步封装：收集全部事件，返回最后一条 done。"""
    final = {}
    for event in stream_test(model, abilities, full=full):
        if progress:
            progress(event)
        if event.get("type") == "done":
            final = event
    return final


# ---------- CLI ----------
def main() -> int:
    ap = argparse.ArgumentParser(description="轻量化模型能力测试（最小 token）")
    ap.add_argument("--endpoint", required=True)
    ap.add_argument("--model-name", required=True)
    ap.add_argument("--model-id", default="")
    ap.add_argument("--api-key", default="")
    ap.add_argument("--api-key-env", default="")
    ap.add_argument("--abilities", default=",".join(ABILITIES))
    ap.add_argument("--timeout", type=float, default=90)
    args = ap.parse_args()
    model = {"endpoint": args.endpoint, "model_name": args.model_name,
             "model_id": args.model_id or args.model_name,
             "api_key": args.api_key, "api_key_env": args.api_key_env,
             "timeout": args.timeout, "extra_body": {}}
    abilities = [a.strip() for a in args.abilities.split(",") if a.strip()]
    for event in stream_test(model, abilities):
        print(f"[{event['type']}] {event.get('message', '')}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
