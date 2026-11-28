import json, os, logging, time
from contextvars import ContextVar
from pathlib import Path
import httpx

log = logging.getLogger("anda.router")
AI_DIR = Path(__file__).parent


def _load_models() -> dict:
    data = json.loads((AI_DIR / "models.json").read_text(encoding="utf-8"))
    return {m["model_id"]: m for m in data.get("models", [])}


_MODELS = _load_models()

# 用户级模型配置通过 ContextVar 注入：每个请求只看到自己的启停/权重/自定义模型/API Key
_USER_MODEL_CONTEXT = ContextVar("anda_user_model_context", default={})


def set_user_context(config: dict):
    return _USER_MODEL_CONTEXT.set(dict(config or {}))


def reset_user_context(token) -> None:
    _USER_MODEL_CONTEXT.reset(token)


def _user_context() -> dict:
    return _USER_MODEL_CONTEXT.get() or {}


def user_context() -> dict:
    """供上层读取当前请求的用户级行为配置（如答题引导模式）。"""
    return dict(_user_context())


# 综合评分：QUALITY_W * 能力分 + SPEED_W * 等待评分 - λ * 成本罚分
# 分比由 test/model_ability_weight/test_weight_ratio.py 回放实测数据确定：
# 0.90 起低成功率模型会成为 chat 首选，安全区间 0.85~0.89，取中点 0.87。
QUALITY_W = 0.87
SPEED_W = 0.13
COST_SENSITIVITY_W = 0.05  # λ = 用户敏感度 s(0~10) × 0.05；s=0 时退化为原两因子公式
_DEFAULT_CALLING_TIME = 8
_CALLING_TIMES = {}


def _all_models() -> dict:
    models = dict(_MODELS)
    for custom in _user_context().get("custom_models") or []:
        if isinstance(custom, dict) and custom.get("model_id"):
            models[custom["model_id"]] = custom
    return models


def _effective_model(model_id: str) -> dict:
    raw = _all_models().get(model_id)
    if not raw:
        return None
    ctx = _user_context()
    model = dict(raw)

    if model.get("custom"):
        model["enabled"] = bool(model.get("enabled", True))
    else:
        disabled = {str(x) for x in ctx.get("disabled_models") or []}
        base_enabled = bool(raw.get("enabled", True))
        model["enabled"] = base_enabled and model_id not in disabled

    weights = dict(model.get("ability_weights") or {})
    weights.update((ctx.get("weight_overrides") or {}).get(model_id) or {})
    model["ability_weights"] = weights
    return model


def _api_key(model: dict) -> str:
    env_key = model.get("api_key_env")
    if not env_key:
        return ""
    user_keys = _user_context().get("api_keys") or {}
    if user_keys.get(env_key):
        return user_keys[env_key]
    return os.environ.get(env_key, "")


def _configured(model: dict) -> bool:
    return bool(not model.get("api_key_env") or _api_key(model))


def _calling_time(model_id: str) -> float:
    user_times = _user_context().get("calling_times") or {}
    if model_id in user_times:
        try:
            return float(user_times[model_id])
        except (TypeError, ValueError):
            pass
    return _CALLING_TIMES.get(model_id, _DEFAULT_CALLING_TIME)


def cost_penalty(price) -> float:
    """价格罚分 P = min(10, price / 15 × 10)，价格越高越贵，最大饱和到 10。"""
    try:
        value = float(price or 0)
    except (TypeError, ValueError):
        value = 0.0
    return max(0.0, min(10.0, value / 15.0 * 10.0))


def cost_sensitivity() -> int:
    """当前用户的成本敏感度 s ∈ [0,10]，默认 0 表示不启用成本惩罚。"""
    try:
        value = int(_user_context().get("cost_sensitivity", 0))
    except (TypeError, ValueError):
        value = 0
    return max(0, min(10, value))


def model_score(model: dict, ability: str) -> float:
    lam = cost_sensitivity() * COST_SENSITIVITY_W
    return QUALITY_W * model["ability_weights"][ability] \
        + SPEED_W * _calling_time(model["model_id"]) \
        - lam * cost_penalty(model.get("price", 0))


def _chain(ability: str):
    # 按综合权重排队，过滤禁用、权重为 0、未配置 API Key 或没有该能力的候选
    cands = []
    for mid, raw in _all_models().items():
        model = _effective_model(mid)
        if not model or not model.get("enabled", True):
            continue
        if model["ability_weights"].get(ability, 0) <= 0:
            continue
        if not _configured(model):
            continue
        cands.append(model)
    if not cands:
        return []
    return [m["model_id"] for m in sorted(cands,
            key=lambda m: model_score(m, ability), reverse=True)]


def chain(ability: str) -> list:
    return _chain(ability)


def model(model_id: str) -> dict:
    effective = _effective_model(model_id)
    if effective is None:
        raise KeyError(model_id)
    return effective


def _has_image(messages: list) -> bool:
    for m in messages or []:
        c = m.get("content")
        if isinstance(c, list) and any(
                isinstance(p, dict) and p.get("type") == "image_url" for p in c):
            return True
    return False


def _vision_filter(chain_ids: list, messages: list) -> list:
    if not _has_image(messages):
        return chain_ids
    vs = []
    for mid in chain_ids:
        effective = _effective_model(mid)
        if effective and effective["ability_weights"].get("vision", 0) > 0:
            vs.append(mid)
    if len(vs) != len(chain_ids):
        log.info("模态白名单 -> 请求带图片，剔除 %d 个非视觉模型，剩余候选：%s",
                 len(chain_ids) - len(vs), " > ".join(vs) if vs else "（空）")
    return vs


def chat_model(model_id: str, messages: list, tools=None):
    # 调用指定单个模型，返回 (message, provider)；网络异常原样抛出，由调用方决定降级
    m = _effective_model(model_id)
    if not m:
        raise KeyError(model_id)
    api_key = _api_key(m)
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    payload = {"messages": messages}
    if tools:
        payload["tools"] = tools
    r = httpx.post(m["endpoint"], headers=headers,
                   json={**payload, **m.get("extra_body", {}), "model": m["model_name"]},
                   timeout=m.get("timeout", 30))
    r.raise_for_status()
    msg = r.json()["choices"][0]["message"]
    if not (msg.get("content") or "").strip() and not msg.get("tool_calls"):
        return None
    return msg, f"{m.get('provider', 'unknown')}:{model_id}"


def chat(ability: str, messages: list, tools=None):
    chain = _vision_filter(_chain(ability), messages)
    log.info("模型路由 -> 能力=%s 候选链=%s (๑•̀ㅂ•́)و✧", ability,
             " > ".join(chain) if chain else "（空）")
    for i, mid in enumerate(chain, 1):
        t0 = time.monotonic()
        try:
            res = chat_model(mid, messages, tools)
        except Exception as e:
            log.warning("模型失败 -> %s：%s（耗时 %.1fs）(＞﹏＜)", mid, e, time.monotonic() - t0)
            continue
        if res is None:
            log.warning("模型空响应 -> %s（content 与 tool_calls 均为空），换下一个候选 (。•́︿•̀。)", mid)
            continue
        msg, provider = res
        log.info("模型命中 -> %s（第 %d/%d 个候选，耗时 %.1fs）ヾ(≧▽≦*)o",
                 mid, i, len(chain), time.monotonic() - t0)
        return msg, provider
    log.warning("模型链全灭 -> 能力=%s，%d 个候选均失败 (╯°□°）╯︵ ┻━┻", ability, len(chain))
    raise NoModelError(ability)


def embed(texts: list):
    for mid in _chain("embedding"):
        m = _effective_model(mid)
        if not m or not m["endpoint"].rstrip("/").endswith("embeddings"):
            continue
        api_key = _api_key(m)
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        t0 = time.monotonic()
        try:
            r = httpx.post(m["endpoint"], headers=headers,
                           json={"model": m["model_name"], "input": texts},
                           timeout=m.get("timeout", 30))
            r.raise_for_status()
            data = sorted(r.json()["data"], key=lambda d: d.get("index", 0))
            if len(data) != len(texts):
                log.warning("嵌入向量数不符 -> %s（要 %d 得 %d），换下一个候选 (。•́︿•̀。)", mid, len(texts), len(data))
                continue
            log.info("模型命中 -> %s（embedding，%d 条向量，耗时 %.1fs）ヾ(≧▽≦*)o",
                     mid, len(data), time.monotonic() - t0)
            return [d["embedding"] for d in data]
        except Exception as e:
            log.warning("模型失败 -> %s（embedding）：%s（耗时 %.1fs）(＞﹏＜)", mid, e, time.monotonic() - t0)
    log.warning("模型链全灭 -> 能力=embedding (╯°□°）╯︵ ┻━┻")
    raise NoModelError("embedding")


_probe_state = {}

def reload_models():
    """重载全局内置模型注册表并清空运行期评分。用户配置仍从 ContextVar 读取。"""
    global _MODELS
    _MODELS = _load_models()
    _probe_state.clear()
    _CALLING_TIMES.clear()
    log.info("全局模型注册表已重载 -> 共 %d 个模型 ヾ(≧▽≦*)o", len(_MODELS))


def status():
    out = {}
    for mid in _all_models():
        m = _effective_model(mid)
        if not m:
            continue
        configured = _configured(m)
        entry = {"ok": configured and m.get("enabled", True),
                 "enabled": m.get("enabled", True),
                 "provider": m.get("provider", "unknown"),
                 "checked_at": None}
        user_probe = _user_context().get("probe_state") or {}
        probe = user_probe.get(mid) or _probe_state.get(mid)
        if probe:
            entry["ok"] = probe["ok"] and configured and entry["enabled"]
            entry["checked_at"] = probe["checked_at"]
            if probe.get("error"):
                entry["error"] = probe["error"]
        out[mid] = entry
    return out


def probe_down() -> dict:
    """文本探活：只对具备 chat 能力且配置了 Key 的模型发 1-token 请求。"""
    results = {}
    checked_at = time.strftime("%Y-%m-%d %H:%M:%S")
    for mid in _all_models():
        m = _effective_model(mid)
        if not m or not m.get("enabled", True):
            continue
        if m["ability_weights"].get("chat", 0) <= 0:
            continue
        api_key = _api_key(m)
        if not api_key:
            continue

        ok, err = False, ""
        t0 = time.monotonic()
        try:
            headers = {"Authorization": f"Bearer {api_key}"}
            r = httpx.post(m["endpoint"], headers=headers,
                           json={"model": m["model_name"],
                                 "messages": [{"role": "user", "content": "hi"}],
                                 "max_tokens": 1},
                           timeout=8)
            if r.status_code >= 400:
                err = f"HTTP {r.status_code}"
            else:
                try:
                    data = r.json()
                except Exception:
                    data = None
                ok = bool(data.get("choices")) if isinstance(data, dict) else False
                if not ok:
                    err = "响应格式不符合预期"
        except Exception as e:
            err = str(e)[:120]

        elapsed = round(time.monotonic() - t0, 2)
        score = max(1, min(10, round(10 - elapsed))) if ok else 0
        results[mid] = {
            "ok": ok,
            "checked_at": checked_at,
            "error": err,
            "elapsed": elapsed,
            "score": score,
        }
        _probe_state[mid] = results[mid]
        _CALLING_TIMES[mid] = score
        log.info("文本探活 -> %s %s，等待评分 %s", mid, "成功" if ok else "失败", score)
    return results


class NoModelError(Exception): pass


def _parse_sse_line(line: str):
    if not line.startswith("data:"):
        return None
    data = line[5:].strip()
    if data == "[DONE]":
        return None
    try:
        return json.loads(data)
    except Exception:
        return None


def chat_stream(ability: str, messages: list, tools=None):
    chain = _vision_filter(_chain(ability), messages)
    for i, mid in enumerate(chain, 1):
        m = _effective_model(mid)
        if not m:
            continue
        api_key = _api_key(m)
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        payload = {"messages": messages, "stream": True, "model": m["model_name"],
                   **m.get("extra_body", {})}
        if tools:
            payload["tools"] = tools
        t0 = time.monotonic()
        log.info("模型路由（流式）-> 尝试 %s（第 %d 个候选）(๑•̀ㅂ•́)و✧", mid, i)
        try:
            with httpx.stream("POST", m["endpoint"], headers=headers,
                              json=payload, timeout=m.get("stream_timeout", m.get("timeout", 30))) as r:
                r.raise_for_status()
                got = False
                pending = {}
                yield {"type": "meta", "provider": f"{m.get('provider', 'unknown')}:{mid}"}
                for line in r.iter_lines():
                    obj = _parse_sse_line(line)
                    if not obj:
                        continue
                    if obj.get("error"):
                        if got:
                            log.warning("流式中断 -> %s：已输出部分内容后模型报错 (＞﹏＜)", mid)
                            yield {"type": "error", "message": "回复中途被模型中断"}
                            return
                        break
                    choice = (obj.get("choices") or [{}])[0]
                    delta = choice.get("delta") or {}
                    for tc in delta.get("tool_calls") or []:
                        got = True
                        slot = pending.setdefault(tc.get("index", 0),
                                                  {"id": "", "name": "", "arguments": ""})
                        if tc.get("id"):
                            slot["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            slot["name"] = fn["name"]
                        if fn.get("arguments"):
                            slot["arguments"] += fn["arguments"]
                    if delta.get("reasoning_content"):
                        got = True
                        yield {"type": "reasoning", "delta": delta["reasoning_content"]}
                    if delta.get("content"):
                        got = True
                        yield {"type": "content", "delta": delta["content"]}
                if pending:
                    log.info("模型命中 -> %s（流式 FC，调用 %s，耗时 %.1fs）ヾ(≧▽≦*)o",
                             mid, [pending[k]["name"] for k in sorted(pending)], time.monotonic() - t0)
                    yield {"type": "fc_tool_calls", "calls": [pending[i] for i in sorted(pending)]}
                    return
                if got:
                    log.info("模型命中 -> %s（流式作答，耗时 %.1fs）ヾ(≧▽≦*)o", mid, time.monotonic() - t0)
                    return
        except Exception as e:
            log.warning("模型失败 -> %s（流式）：%s（耗时 %.1fs）(＞﹏＜)", mid, e, time.monotonic() - t0)
    try:
        msg, provider = chat(ability, messages, tools)
        yield {"type": "meta", "provider": provider}
        if msg.get("tool_calls"):
            yield {"type": "fc_tool_calls", "calls": [
                {"id": tc.get("id", ""), "name": (tc.get("function") or {}).get("name", ""),
                 "arguments": (tc.get("function") or {}).get("arguments")}
                for tc in msg["tool_calls"]]}
        else:
            yield {"type": "content", "delta": msg.get("content") or ""}
    except Exception as e:
        log.warning("stream fallback failed (＞﹏＜): %s", e)
