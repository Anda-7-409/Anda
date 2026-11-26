# TODO: 以后部署添加日志记录
import json, os, logging, time
from pathlib import Path
import httpx

log = logging.getLogger("anda.router")
AI_DIR = Path(__file__).parent

_MODELS = {m["model_id"]: m for m in json.loads(
    (AI_DIR / "models.json").read_text("utf-8"))["models"]}

# 综合权重系数：最终得分 = QUALITY_W * 质量分 + SPEED_W * 等待评分
# Calling_time 是"等待评分"：等待越久给分越低（值越大=越快=越好），与 ability_weights 同为正向分，直接相加；
# 即调用方原始公式 model_weights = Calling_time * X + ability_weights * Y。
# 两项各调 0~1 之间的比重，如更看重速度改 0.5/0.5
QUALITY_W = 0.7
SPEED_W = 0.3
_DEFAULT_CALLING_TIME = 8   # 首轮探活前（及探活不覆盖的非 chat 能力）的等待评分兜底值

def _chain(ability: str):
    # 按综合权重给模型排队，过滤掉权重为 0、没配 API Key、或压根没这能力的候选——安答的候选链，本质是场层层淘汰赛 (๑•̀ㅂ•́)و✧
    cands = [m for m in _MODELS.values()
             if m["ability_weights"].get(ability, 0) > 0
             and (not m.get("api_key_env") or os.getenv(m["api_key_env"]))]
    if not cands:
        return []
    def score(m):
        return QUALITY_W * m["ability_weights"][ability] \
             + SPEED_W * m.get("Calling_time", _DEFAULT_CALLING_TIME)
    return [m["model_id"] for m in sorted(cands, key=score, reverse=True)]

def chain(ability: str) -> list:
    # 公开候选链查询：工具层（如 image_understand）需要逐个候选调用、校验失败再降级，得知道链里都有谁
    return _chain(ability)

def model(model_id: str) -> dict:
    # 单模型配置查询（含 ability_weights，工具层用它判断模型类型：纯 OCR 还是 VLM）
    return _MODELS[model_id]

def _has_image(messages: list) -> bool:
    # messages 里是否带图片（content 为分块列表且含 image_url 块）
    for m in messages or []:
        c = m.get("content")
        if isinstance(c, list) and any(
                isinstance(p, dict) and p.get("type") == "image_url" for p in c):
            return True
    return False

def _vision_filter(chain_ids: list, messages: list) -> list:
    # 模态白名单：带图片的请求只允许路由到具备 vision 能力的模型，
    # 防止图片被分给纯文本模型（纯文本模型见图就瞎，还白白烧一次调用）
    if not _has_image(messages):
        return chain_ids
    vs = [mid for mid in chain_ids if _MODELS[mid]["ability_weights"].get("vision", 0) > 0]
    if len(vs) != len(chain_ids):
        log.info("模态白名单 -> 请求带图片，剔除 %d 个非视觉模型，剩余候选：%s",
                 len(chain_ids) - len(vs), " > ".join(vs) if vs else "（空）")
    return vs

def chat_model(model_id: str, messages: list, tools=None):
    # 调用指定单个模型（工具层逐候选降级用），返回 (message, provider)；
    # 网络异常原样抛出、内容与 tool_calls 全空返回 None——由调用方决定是否降级到下一个候选
    m = _MODELS[model_id]
    headers = {"Authorization": f"Bearer {os.environ[m['api_key_env']]}"
               } if m.get("api_key_env") else {}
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
    # 返回 (message, provider)，全部失败时抛 NoModelError(路由层转错误码 11)——模型链全灭这种惨案，最好一辈子别摊上 (╯°□°）╯︵ ┻━┻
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
    # 文本向量化：embeddings 端点与 chat 不同，按 embedding 权重滑链；
    # 返回与 texts 等长的向量列表，全部失败抛 NoModelError——向量都吐不出来，这位候选先歇着吧 (＞﹏＜)
    for mid in _chain("embedding"):
        m = _MODELS[mid]
        if not m["endpoint"].rstrip("/").endswith("embeddings"):
            continue
        headers = {"Authorization": f"Bearer {os.environ[m['api_key_env']]}"
                   } if m.get("api_key_env") else {}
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

_probe_state = {}   # model_id -> {"ok": bool, "checked_at": "HH:MM:SS", "error": str}

def status():
    # /health 用：已探活模型返回最近一次真实探活结果，没探过的只能退回配置检查凑合 (´･ω･`)
    out = {}
    for mid, m in _MODELS.items():
        configured = bool(not m.get("api_key_env") or os.getenv(m["api_key_env"]))
        entry = {"ok": configured, "checked_at": None}
        probe = _probe_state.get(mid)
        if probe:
            entry["ok"] = probe["ok"] and configured
            entry["checked_at"] = probe["checked_at"]
            if probe.get("error"):
                entry["error"] = probe["error"]
        out[mid] = entry
    return out

def probe_down():
    # 低频轻量探活：对已配置密钥的 chat 模型发 1-token 请求，结果写入 _probe_state 供 /health 展示；
    # 仅记录不熔断（真实调用的降级仍由 chat() 自身的滑链承担），探活失败不影响业务路由。
    # 免费额度金贵，1-token 已是探活界的极限省法，再多真舍不得 (。•́︿•̀。)
    for mid, m in _MODELS.items():
        if not (m.get("api_key_env") and os.getenv(m["api_key_env"])):
            continue
        if m["ability_weights"].get("chat", 0) <= 0:
            continue
        ok, err = False, ""
        t0 = time.monotonic()
        try:
            r = httpx.post(m["endpoint"],
                           headers={"Authorization": f"Bearer {os.environ[m['api_key_env']]}"},
                           json={"model": m["model_name"],
                                 "messages": [{"role": "user", "content": "hi"}],
                                 "max_tokens": 1},
                           timeout=8)
            ok = r.status_code < 400
            if not ok:
                err = f"HTTP {r.status_code}"
        except Exception as e:
            err = str(e)[:120]
        elapsed = time.monotonic() - t0
        _probe_state[mid] = {"ok": ok, "checked_at": time.strftime("%H:%M:%S"),
                             "error": err, "elapsed": round(elapsed, 2)}
        if ok:
            # 用实测返回时间量化等待评分：score = 10 - 秒数，钳制 1~10（越快分越高），
            # 写回 Calling_time 供 _chain() 综合排序——该字段为纯运行期字段，models.json 无需配置
            score = max(1, min(10, round(10 - elapsed)))
            m["Calling_time"] = score
            log.info("探活量化 -> %s 返回 %.2fs，等待评分更新为 %d", mid, elapsed, score)
        else:
            # 探活失败 = 模型当下不可用（限流/超时/宕机）：等待评分清零，沉到候选链底当备胎；
            # 下轮探活恢复后自动按实测耗时重新打分
            m["Calling_time"] = 0
            log.warning("探活失败 -> %s：%s，等待评分更新为 0 (＞﹏＜)", mid, err or "HTTP错误")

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
    # 流式生成器，全部失败则降级使用非流式；带 tools 时支持 function calling：
    # 模型决定调工具时产出 {"type":"fc_tool_calls","calls":[{id,name,arguments}]}，
    # 由调用方执行工具后以 role:"tool" 回填消息再发起下一轮
    chain = _vision_filter(_chain(ability), messages)
    for i, mid in enumerate(chain, 1):
        m = _MODELS[mid]
        headers = {"Authorization": f"Bearer {os.environ[m['api_key_env']]}"
                   } if m.get("api_key_env") else {}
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
                pending = {}   # index -> {"id","name","arguments"}（流式 tool_calls 按 index 分片到达，得攒齐了再拼，急不得）
                yield {"type": "meta", "provider": f"{m.get('provider', 'unknown')}:{mid}"}
                for line in r.iter_lines():
                    obj = _parse_sse_line(line)
                    if not obj:
                        continue
                    if obj.get("error"):
                        # 流内错误：SSE建立连接后返回HTTP200，错误藏在data块里——最坑的设计，状态码看着健康，肚子里全是坏消息 (＞﹏＜)
                        if got:
                            log.warning("流式中断 -> %s：已输出部分内容后模型报错 (＞﹏＜)", mid)
                            yield {"type": "error", "message": "回复中途被模型中断"}
                            return
                        break   # 首块前就报错：该模型直接判负，换下一位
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
                            slot["name"] = fn["name"]          # name 整体到达，直接覆盖
                        if fn.get("arguments"):
                            slot["arguments"] += fn["arguments"]   # arguments 分片追加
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
    # 如果全部流式失败则采用非流式（流不动就不流了，回复总得送达 (。•́︿•̀。)）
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