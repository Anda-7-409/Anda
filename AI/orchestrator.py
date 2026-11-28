import json, secrets, logging, time
from contextvars import ContextVar

import httpx

from AI import model_router, prompts
log = logging.getLogger("anda.orchestrator")
TOOLS = {}

_USER_TOOL_CONTEXT = ContextVar("anda_user_tool_context", default={})


def set_tool_context(config: dict):
    return _USER_TOOL_CONTEXT.set(dict(config or {}))


def reset_tool_context(token) -> None:
    _USER_TOOL_CONTEXT.reset(token)


def _user_tool_context() -> dict:
    return _USER_TOOL_CONTEXT.get() or {}


def _call_custom_tool(item: dict, task: str) -> dict:
    endpoint = item.get("endpoint") or ""
    method = str(item.get("method") or "POST").upper()
    timeout = item.get("timeout", 15)
    headers = {"Content-Type": "application/json"}
    if item.get("api_key"):
        headers["Authorization"] = f"Bearer {item['api_key']}"

    try:
        if method == "GET":
            r = httpx.get(endpoint, headers=headers, params={"task": task}, timeout=timeout)
        else:
            body = dict(item.get("body_template") or {})
            body["task"] = task
            r = httpx.post(endpoint, headers=headers, json=body, timeout=timeout)
        if r.status_code >= 400:
            return {"ok": False, "message": f"自定义技能返回 HTTP {r.status_code}"}
        try:
            data = r.json()
        except Exception:
            data = {"text": (r.text or "")[:4000]}
        return {"ok": True, "data": data}
    except Exception as exc:
        return {"ok": False, "message": f"自定义技能调用失败：{exc}"}


def _custom_tool_cfg(item: dict) -> dict:
    return {
        "desc": item.get("desc") or "用户自定义技能",
        "keywords": (),
        "exclude": (),
        "custom": True,
        "fn": lambda utterance, user_id, refs: _call_custom_tool(item, utterance),
    }


def _active_tools() -> dict:
    tools = dict(TOOLS)
    ctx = _user_tool_context()
    for name in ctx.get("disabled_tools") or []:
        tools.pop(str(name), None)
    for item in ctx.get("custom_tools") or []:
        if isinstance(item, dict) and item.get("name") and item.get("enabled", True):
            tools[item["name"]] = _custom_tool_cfg(item)
    return tools

_MAX_ROUNDS = 2   # function calling 最多轮数（契约 2.3：单轮≤4次工具调用，最多2轮——模型话痨也得给它立规矩）
_MAX_CALLS = 4

def _match(utterance: str):
    # 离线兜底：关键词匹配选工具（FC 不可用时才走这条老路，大保底 (¬‿¬)）
    hit = []
    for name, cfg in _active_tools().items():
        if any(k in utterance for k in cfg.get("exclude", [])):
            continue
        if any(k in utterance for k in cfg.get("keywords", [])):
            hit.append(name)
    return hit

_PROMISE_WORDS = ("我来", "让我来", "我帮你", "为你生成", "为你画", "为你写",
                  "正在为你", "马上为你", "这就为你")

def _is_promise(answer: str) -> bool:
    # 模型口头承诺要执行却没调工具（FC 抖动的经典表演）：有承诺词且没有给出任何真实链接/结果
    a = (answer or "").strip()
    return bool(a) and any(w in a for w in _PROMISE_WORDS) and "http" not in a


_IMAGE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")
_IMAGE_HINT = ("课表", "课程", "图", "截图", "照片", "识别", "添加", "编写", "写上", "整理", "看看")


def _ref_file_name(ref):
    if isinstance(ref, dict):
        return str(ref.get("file_name") or ref.get("name") or ref.get("filename") or "")
    return str(ref or "")


def _has_image_ref(refs) -> bool:
    return any(_ref_file_name(r).lower().endswith(_IMAGE_EXT) for r in (refs or []))


def _need_forced_image(refs, utterance, tool_calls) -> bool:
    # 图片就在本次 refs 里，模型却没调 image_understand：不能让它以“看不到图片”为由追问用户
    if not _has_image_ref(refs):
        return False
    if any(t.get("tool_name") == "image_understand" for t in tool_calls):
        return False
    return any(k in (utterance or "") for k in _IMAGE_HINT)


def _force_image(utterance, user_id, refs) -> dict:
    task = (utterance or "").strip() or "识别这张图片"
    return _exec({"name": "image_understand",
                  "arguments": json.dumps({"task": task}, ensure_ascii=False)},
                 utterance, user_id, refs)

def _fc_tools():
    # TOOLS 注册表 → OpenAI function calling 工具规格；desc 来自 agent_service 注册内容
    return [{"type": "function", "function": {
                "name": name, "description": cfg.get("desc", ""),
                "parameters": {"type": "object", "properties": {
                    "task": {"type": "string", "description":
                             "要执行的任务描述。必须包含工具所需的具体参数（课程名/时间/地点/查询问题/引用文件名等），保留用户原话中的关键细节；若信息在本次引用/上传的图片或文件里，先调用 image_understand / doc_parse 读取真实内容，不要直接追问或编造；确实缺少且工具也取不到时才向用户追问。所有工具只接受这一个字符串参数。"}},
                    "required": ["task"]}}}
            for name, cfg in _active_tools().items()]

def _exec(call: dict, utterance: str, user_id: int, refs) -> dict:
    # 执行一次工具调用（FC 与关键词兜底共用）；模型提炼的 task 优先于用户原话，失败不抛出（ok 字段防幻觉——模型一上头就开始编，信不得）
    name = (call.get("name") or "").strip()
    t0 = time.monotonic()
    task_brief = (utterance or "").replace("\n", " ")[:40]
    log.info("工具调用开始 -> %s（user_id=%s，task=%s）(๑•̀ㅂ•́)و✧", name or "unknown", user_id, task_brief)
    try:
        args = json.loads(call.get("arguments") or "{}")
        if not isinstance(args, dict):
            args = {}
    except Exception:
        args = {}
    task = (args.get("task") or args.get("utterance") or "").strip() or utterance
    cfg = _active_tools().get(name)
    if not cfg:
        log.warning("工具调用失败 -> %s：未注册的工具 (＞﹏＜)", name or "unknown")
        return {"tool_name": name or "unknown", "status": "fail",
                "result": {"ok": False, "error": "未注册的工具"}}
    try:
        result = cfg["fn"](utterance=task, user_id=user_id, refs=list(refs or []))
    except Exception as e:
        log.warning("工具调用失败 -> %s：执行异常 %s（耗时 %.1fs）(╯°□°）╯︵ ┻━┻", name, e, time.monotonic() - t0)
        result = {"ok": False, "code": 51, "message": f"工具执行异常：{e}"}
    ok = bool(result.get("ok"))
    log.info("工具调用结束 -> %s：%s（耗时 %.1fs）", name,
             "成功" if ok else f"失败 ok={result.get('ok')} msg={str(result.get('message') or result.get('error') or '')[:80]}",
             time.monotonic() - t0)
    return {"tool_name": name, "status": "ok" if ok else "fail", "result": result}

def _normalize(ctx):
    # 历史只保留「用户问题 → 工具结果 → 最终回答」：reasoning 片段一律不取，未知角色直接丢弃。
    # 工具消息转成普通 user 文本（带工具名），避免 OpenAI 兼容接口对裸 tool role 的 tool_call_id 要求。
    out = []
    for m in ctx or []:
        role = m.get("role")
        content = str(m.get("content") or "").strip()
        if not content:
            continue
        if role == "tool":
            name = str(m.get("tool") or "tool")
            out.append({"role": "user", "content": f"[工具调用 {name}] {content[:2000]}"})
        elif role == "ai":
            out.append({"role": "assistant", "content": content})
        elif role == "user":
            out.append({"role": "user", "content": content})
    return out


_FACT_QUERY_MARKERS = (
    "请假", "销假", "休假", "校规", "校纪", "制度", "规定", "流程", "办事", "指南",
    "申请", "材料", "怎么办", "如何办理", "什么时候", "在哪里", "几点",
    "奖学金", "助学金", "军训", "报到", "开学", "保研", "转专业", "校园跑", "体测",
    "晚自习", "校医院", "快递", "校园卡", "热水", "断电", "断网", "空调",
    "图书馆", "佳山", "秀山", "校区", "四六级", "理发", "安工大", "安徽工业大学",
    "学费", "缴费", "证件照", "校园网", "食堂", "宿舍", "寝室",
)
_THINKING_QUERY_MARKERS = (
    "解题", "做题", "题目", "证明", "推导", "计算", "论文", "作文",
    "思路", "编程题", "代码题", "解答", "讲题",
)
_FACT_HIT_THRESHOLD = 0.56   # 与 knowledge.SIM_THRESHOLD 一致：低于此分不算真正命中，不直接引用


def _is_fact_query(utterance: str) -> bool:
    """制度/事实查询走直答通路；作业/思考类问题留给引导模式。思考特征优先，避免误分流。"""
    u = utterance or ""
    if any(k in u for k in _THINKING_QUERY_MARKERS):
        return False
    return any(k in u for k in _FACT_QUERY_MARKERS)


def _tool_answer(tool_calls: list) -> str:
    """从工具结果里直接取 data.answer（knowledge 等工具已写好完整回答）。"""
    for t in tool_calls or []:
        if t.get("status") != "ok":
            continue
        result = t.get("result") or {}
        data = result.get("data") if isinstance(result, dict) else None
        if isinstance(data, dict):
            text = str(data.get("answer") or "").strip()
            if text:
                return text
    return ""


def _fact_answer(tool_calls: list, utterance: str) -> str:
    """制度/事实查询：知识库命中分达阈值时直接引用智库 answer，绕过引导模式。"""
    if not _is_fact_query(utterance):
        return ""
    for t in tool_calls or []:
        if t.get("tool_name") != "knowledge" or t.get("status") != "ok":
            continue
        data = (t.get("result") or {}).get("data") or {}
        hits = data.get("hits") or []
        best = max((float(h.get("score") or 0) for h in hits if isinstance(h, dict)), default=0.0)
        if best >= _FACT_HIT_THRESHOLD:
            text = str(data.get("answer") or "").strip()
            if text:
                return text
    return ""


def _direct_answer(tool_calls: list, utterance: str) -> tuple:
    """场景分流：制度/事实查询直出智库答案；其余仅在引导模式关闭时直取工具答案。"""
    fact = _fact_answer(tool_calls, utterance)
    if fact:
        return fact, "knowledge-answer"
    if not model_router.user_context().get("guidance_mode", True):
        answer = _tool_answer(tool_calls)
        if answer:
            return answer, "tool-answer"
    return "", ""


def _final_prompt(tool_calls: list) -> str:
    """知识库检索用带条目引用的精确指令；其他工具用通用强制落笔指令。"""
    if any(t.get("tool_name") == "knowledge" for t in tool_calls or []):
        return prompts.P("orchestrator.final_after_tools_knowledge")
    return prompts.P("orchestrator.final_after_tools")


def _system_prompt(utterance: str = "") -> str:
    prompt = prompts.P("orchestrator.sys_fc")
    # 制度/事实查询没有「引导」价值，注入引导规则反而会让模型扣着答案不给；作业/思考类才启用。
    if not _is_fact_query(utterance) and model_router.user_context().get("guidance_mode", True):
        prompt += "\n\n" + prompts.P("orchestrator.guidance_mode")
    return prompt


def run(user_id, utterance, ctx=None, ref_block="", refs=None):
    t0 = time.monotonic()
    log.info("Agent 开始 -> user_id=%s utterance=%s（refs=%d）(๑•̀ㅂ•́)و✧",
             user_id, (utterance or "").replace("\n", " ")[:40], len(refs or []))
    user_msg = f"{ref_block}\n\n{utterance}" if ref_block else utterance
    messages = [*_normalize(ctx), {"role": "user", "content": user_msg}]
    messages.insert(0, {"role": "system", "content": _system_prompt(utterance)})
    tool_calls, answer, provider = [], "", ""

    # 图片引用先读图：本次带了图片且请求涉及图片内容时，确定性地先取识别结果再进 FC。
    # 识别结果回填后，模型才能据此继续调用 schedule_add（否则它看不到图，只会追问用户）。
    fc_tools = _fc_tools()
    if _need_forced_image(refs, utterance, []):
        log.warning("图片引用预读 -> 先调用 image_understand 取得真实识别结果 (๑•̀ㅂ•́)و✧")
        forced = _force_image(utterance, user_id, refs)
        tool_calls.append(forced)
        messages.append({"role": "user",
                         "content": prompts.P("orchestrator.image_result_block",
                                              block=f"[{forced['tool_name']}] {forced['result']}",
                                              utterance=utterance)})
        fc_tools = [t for t in fc_tools if t["function"]["name"] != "image_understand"]

    # 主路径：function calling——模型自动识别要调的工具，结果回填后可继续调用（多轮）
    for _round in range(_MAX_ROUNDS):
        try:
            msg, provider = model_router.chat("tool_use", messages, tools=fc_tools)
        except Exception as e:
            log.warning("FC 轮次 %s 调用失败 (＞﹏＜)：%s", _round, e)
            break
        tc_list = (msg.get("tool_calls") or [])[:_MAX_CALLS]
        if not tc_list:
            answer = (msg.get("content") or "").strip()
            log.info("FC 直答 -> 第 %d 轮模型未发起工具调用 (¬‿¬)", _round + 1)
            break
        calls = [{"id": tc.get("id", ""), "name": (tc.get("function") or {}).get("name", ""),
                  "arguments": (tc.get("function") or {}).get("arguments")} for tc in tc_list]
        log.info("FC 第 %d 轮 -> 发起 %d 个工具调用: %s (๑•̀ㅂ•́)و✧",
                 _round + 1, len(calls), [c["name"] for c in calls])
        executed = [_exec(c, utterance, user_id, refs) for c in calls]
        tool_calls.extend(executed)
        messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": tc_list})
        messages.extend({"role": "tool", "tool_call_id": c["id"],
                         "content": json.dumps(e["result"], ensure_ascii=False)}
                        for c, e in zip(calls, executed))

    # 两轮 FC 都没产出非空最终回答：工具自带完整 answer（knowledge.data.answer）时直接返回，
    # 不再让模型多润色一轮——省一次调用，也避免它把写好的流程/条目引用改丢 (๑•̀ㅂ•́)و✧
    if not answer and tool_calls:
        direct, direct_provider = _direct_answer(tool_calls, utterance)
        if direct:
            answer, provider = direct, direct_provider
            log.info("工具直答兜底 -> 两轮无最终回答，直接采用 data.answer（%d 字）", len(answer))

    # 无回答，或 FC 只口头承诺没执行（关键词命中时）→ 走兜底补工具结果（光说不练的家伙，兜底来治 (。•́︿•̀。)）
    if not tool_calls and answer and _is_promise(answer) and _match(utterance):
        log.info("承诺检测触发 -> 模型口头承诺未执行工具，走兜底 (´･ω･`)")
    if not answer or (not tool_calls and _is_promise(answer) and _match(utterance)):
        if tool_calls:
            # FC 已执行过工具但轮数用尽还没有回答：让模型基于工具结果做最终总结
            # （否则消息以 role:"tool" 结尾，无工具表的 general 调用会模仿出 <tool_call> 文本——被坑过才懂得设防）
            log.info("FC 总结 -> 工具已执行但无回答，让模型基于结果总结 (´･ω･`)")
            messages.append({"role": "user",
                             "content": _final_prompt(tool_calls)})
        else:   # FC 不可用/未执行才走关键词兜底；已执行过工具就不重复执行（防重复写库，写重了数据就双倍快乐了）
            kw_names = _match(utterance)[:_MAX_CALLS]
            if kw_names:
                log.info("关键词兜底 -> 命中: %s (¬‿¬)", kw_names)
            for name in kw_names:
                tool_calls.append(_exec({"name": name, "arguments": "{}"}, utterance, user_id, refs))
            if tool_calls:
                block = "\n".join(f"[{t['tool_name']}] {t['result']}" for t in tool_calls)
                messages.append({"role": "user",
                                 "content": prompts.P("orchestrator.tool_result_block",
                                                      block=block, utterance=utterance)})
                messages.append({"role": "user",
                                 "content": _final_prompt(tool_calls)})
        try:
            msg, provider = model_router.chat("general", messages)
            answer = (msg or {}).get("content") or ""
        except Exception as e:
            log.warning("%s 模型调用失败 (＞﹏＜)：%s", provider, e)

    if not answer:   # 全部在线模型挂了：最后试本地离线模型（mimo9b，断网/断API也能答——压箱底的救命稻草 (´•̥ω•̥`)）
        log.info("离线降级 -> 在线链路无回答，尝试本地离线模型 (。•́︿•̀。)")
        try:
            msg, provider = model_router.chat("offline", messages)
            answer = (msg or {}).get("content") or ""
        except Exception as e:
            log.warning("%s 离线模型调用失败 (＞﹏＜)：%s", provider, e)

    if not answer:
        answer, provider = prompts.P("orchestrator.demo"), "demo"
        log.warning("演示兜底 -> 全部链路不可用，返回演示文案 (´•̥ω•̥`)")

    log.info("Agent 完成 -> provider=%s，工具 %d 次（成功 %d），answer %d 字，总耗时 %.1fs ヾ(≧▽≦*)o",
             provider, len(tool_calls),
             len([t for t in tool_calls if t["status"] == "ok"]), len(answer),
             time.monotonic() - t0)
    return{
        "answer": answer,
        "tool_calls": tool_calls,
        "actions_taken": [t["tool_name"] for t in tool_calls if t["status"] == "ok"],
        "needs_confirm": False,
        "action_id": secrets.token_hex(4),
        "provider": provider,
    }

def run_stream(user_id, utterance, ctx=None, ref_block="", refs=None):
    # 流式版：主路径 FC 多轮（模型自动选工具，事件照常流式），不可用时退回关键词匹配兜底
    t0 = time.monotonic()
    log.info("Agent 开始（流式）-> user_id=%s utterance=%s（refs=%d）(๑•̀ㅂ•́)و✧",
             user_id, (utterance or "").replace("\n", " ")[:40], len(refs or []))
    user_msg = f"{ref_block}\n\n{utterance}" if ref_block else utterance
    messages = [*_normalize(ctx), {"role": "user", "content": user_msg}]
    messages.insert(0, {"role": "system", "content": _system_prompt(utterance)})
    tool_calls, answer, provider = [], "", ""

    # 图片引用预读（流式）：先广播工具事件与识别结果，再让 FC 基于真实内容决定是否写课表
    fc_tools = _fc_tools()
    if _need_forced_image(refs, utterance, []):
        log.warning("图片引用预读（流式）-> 先调用 image_understand (๑•̀ㅂ•́)و✧")
        yield {"type": "tool_start", "names": ["image_understand"]}
        forced = _force_image(utterance, user_id, refs)
        tool_calls.append(forced)
        yield {"type": "tools", "tool_calls": [forced]}
        messages.append({"role": "user",
                         "content": prompts.P("orchestrator.image_result_block",
                                              block=f"[{forced['tool_name']}] {forced['result']}",
                                              utterance=utterance)})
        fc_tools = [t for t in fc_tools if t["function"]["name"] != "image_understand"]

    for _round in range(_MAX_ROUNDS):
        calls = []
        answer_at_round_start = answer
        if _round == 1:   # 第 2 轮开考前递条子：结果已回填、强制落笔（推理模型不再长考，肉眼可感的提速）
            messages.append({"role": "user", "content":
                             _final_prompt(tool_calls) + " 只有确实还缺信息时才再调用一次工具。"})
        try:
            for ev in model_router.chat_stream("tool_use", messages, tools=fc_tools):
                if ev["type"] == "fc_tool_calls":
                    calls = ev["calls"][:_MAX_CALLS]
                    if calls:   # 模型已发起调用：先广播"正在调用工具"，执行完成再发 tools 结果
                        log.info("FC 第 %d 轮（流式）-> 发起 %d 个工具调用: %s (๑•̀ㅂ•́)و✧",
                                 _round + 1, len(calls), [c.get("name") for c in calls])
                        yield {"type": "tool_start",
                               "names": [c.get("name") or "unknown" for c in calls]}
                elif ev["type"] == "meta":
                    provider = ev["provider"]
                elif ev["type"] == "content":
                    answer += ev["delta"]
                    yield ev
                else:
                    yield ev   # reasoning / error 等原样透传
        except Exception as e:
            log.warning("FC 轮次 %s 调用失败 (＞﹏＜)：%s", _round, e)   
            break
        if not calls:
            if answer.strip():
                log.info("FC 直答（流式）-> 第 %d 轮模型未发起工具调用 (¬‿¬)", _round + 1)
            break   # 无调用：直接作答或 FC 不可用（无内容也无调用）→ 跳出走兜底
        # 注意：模型可能"引导文本 + 工具调用"同时输出（如先流式说"好的，帮你添加课表"
        # 再发起 image_understand）——这段引导语已流给前端展示，但不算最终回答，
        # 回退本轮累计，避免两轮都只吐引导语时被误判成"已有回答"（被模型摆过一道换来的教训 (＞﹏＜)）
        answer = answer_at_round_start
        executed = [_exec(c, utterance, user_id, refs) for c in calls]
        tool_calls.extend(executed)
        yield {"type": "tools", "tool_calls": executed}
        messages.append({"role": "assistant", "content": "", "tool_calls": [
            {"id": c["id"], "type": "function",
             "function": {"name": c["name"], "arguments": c.get("arguments") or "{}"}}
            for c in calls]})
        messages.extend({"role": "tool", "tool_call_id": c["id"],
                         "content": json.dumps(e["result"], ensure_ascii=False)}
                        for c, e in zip(calls, executed))

    # 两轮流式 FC 都没产出非空最终回答：工具自带完整 answer 时直接返回，done 事件会覆盖前端已显示的引导语
    if not answer.strip() and tool_calls:
        direct, direct_provider = _direct_answer(tool_calls, utterance)
        if direct:
            answer, provider = direct, direct_provider
            log.info("工具直答兜底（流式）-> 两轮无最终回答，直接采用 data.answer（%d 字）", len(answer))

    # 无回答，或 FC 只口头承诺没执行（关键词命中时）→ 走兜底补工具结果（光说不练的家伙，兜底来治 (。•́︿•̀。)）
    if not tool_calls and answer.strip() and _is_promise(answer) and _match(utterance):
        log.info("承诺检测触发 -> 模型口头承诺未执行工具，走兜底 (´･ω･`)")
    if not answer.strip() or (not tool_calls and _is_promise(answer) and _match(utterance)):
        if tool_calls:
            # FC 已执行过工具但轮数用尽：让模型基于工具结果做最终总结（防止模仿出 <tool_call> 文本）
            log.info("FC 总结 -> 工具已执行但无回答，让模型基于结果总结 (´･ω･`)")
            messages.append({"role": "user",
                             "content": _final_prompt(tool_calls)})
        else:   # FC 没执行过工具时才走关键词兜底（防重复写库，写重了数据就双倍快乐了）
            kw_calls = []
            kw_names = _match(utterance)[:_MAX_CALLS]
            if kw_names:
                log.info("关键词兜底 -> 命中: %s (¬‿¬)", kw_names)
                yield {"type": "tool_start", "names": kw_names}   # 与 FC 路径一致：执行前先广播"正在调用工具"
            for name in kw_names:
                entry = _exec({"name": name, "arguments": "{}"}, utterance, user_id, refs)
                kw_calls.append(entry)
                tool_calls.append(entry)
            if kw_calls:
                yield {"type": "tools", "tool_calls": kw_calls}
                block = "\n".join(f"[{t['tool_name']}] {t['result']}" for t in kw_calls)
                messages.append({"role": "user",
                                 "content": prompts.P("orchestrator.tool_result_block",
                                                      block=block, utterance=utterance)})
                messages.append({"role": "user",
                                 "content": _final_prompt(tool_calls)})
        for ev in model_router.chat_stream("general", messages):
            if ev["type"] == "meta":
                provider = ev["provider"]
            elif ev["type"] == "content":
                answer += ev["delta"]
                yield ev
            elif ev["type"] == "reasoning":
                yield ev

    if not answer.strip():   # 全部在线模型挂了：最后试本地离线模型（mimo9b，断网/断API也能答——压箱底的救命稻草 (´•̥ω•̥`)）
        log.info("离线降级 -> 在线链路无回答，尝试本地离线模型 (。•́︿•̀。)")
        try:
            for ev in model_router.chat_stream("offline", messages):
                if ev["type"] == "meta":
                    provider = ev["provider"]
                elif ev["type"] == "content":
                    answer += ev["delta"]
                    yield ev
                elif ev["type"] == "reasoning":
                    yield ev
        except Exception as e:
            log.warning("离线模型也挂了 (＞﹏＜)： %s", e)

    if not answer.strip():
        answer, provider = prompts.P("orchestrator.demo"), "demo"
        log.warning("演示兜底 -> 全部链路不可用，返回演示文案 (´•̥ω•̥`)")
        yield {"type": "content", "delta": answer}

    log.info("Agent 完成（流式）-> provider=%s，工具 %d 次（成功 %d），answer %d 字，总耗时 %.1fs ヾ(≧▽≦*)o",
             provider, len(tool_calls),
             len([t for t in tool_calls if t["status"] == "ok"]), len(answer),
             time.monotonic() - t0)
    yield {"type": "done", "answer": answer, "provider": provider,
           "actions_taken": [t["tool_name"] for t in tool_calls if t["status"] == "ok"],
           "needs_confirm": False, "action_id": secrets.token_hex(4)}
