import json
from datetime import datetime

from AI import orchestrator, prompts
from sqlalchemy.orm import Session

from Backend.models.memo import Memo
from Backend.models.user import User
from Backend.service import (chat_history_service, memo_service, nav_service, reminder_service,
                             schedule_service, stats_service, upload_service)
from Backend.service import ics_service
from tool import web_search   
from tool import doc_parse    
from tool import image_understand  
from tool import code_gen
from tool import image_gen
from tool import knowledge
from tool import translation

orchestrator.TOOLS["schedule_query"] = {
    "desc": """功能：只读查询用户课表中已有课程，可按星期、节次或日期回答课程安排。
调用：用户问“今天有什么课”“周三下午有课吗”“高数第几节”时使用。例：“今天下午有课吗？”
输入 task：写清查询范围（今天/某天/星期几/某时间段），不要编造课程。
输出：课程列表（课程名、星期、节次、教室、教师）或空结果说明。
排除：新增/修改/删除课程不要用本工具；设置提醒用 reminder_set；校园制度查询用 knowledge。""",
    "keywords": ("课表", "上课", "有课", "没课", "什么课", "哪些课", "几节课", "几点上课", "几点下课",
                 "上什么", "课程安排", "日程", "这周课", "全周课", "几号上课", "今天有", "明天有"),
    "exclude": ("添加", "加课", "加节", "加门", "加进", "加到", "课表加", "往课表", "记到课表", "记进课表",
                "进课表", "到课表", "新增", "新建", "录入", "排课", "录课", "删除", "移除", "提醒", "备忘"),
    "fn": schedule_service.query_tool,
}

orchestrator.TOOLS["schedule_add"] = {
    "desc": """功能：把新课程写入用户课表。
调用：用户明确要求添加、录入、排课到课表，且提供课程名和星期/节次时使用。例：“帮我加一门周三第3-4节的高数，明理楼A101”。
输入 task：必须包含课程名、星期、开始-结束节次；地点、教师可选；缺少必要信息时先向用户追问。
输出：新增结果或解析失败原因。
排除：查询课表用 schedule_query；设置提醒用 reminder_set；不要用于删除或修改已有课程。""",
    "keywords": ("添加课程", "加课", "加一节", "加一堂", "加一门", "加个课", "加节课", "加门课", "这节课加",
                 "新增课程", "新建课程", "录入", "加进课表", "加到课表", "加入课表", "排课", "录课",
                 "记到课表", "记进课表", "课表加", "往课表", "安排课", "安排一节",
                 "有一堂数", "有一节", "有门课", "有堂课"),
    "exclude": ("几点", "什么时", "多少节", "删除", "移除", "取消"),
    "fn": schedule_service.add_tool,
}

orchestrator.TOOLS["memo_list"] = {
    "desc": """功能：查看当前用户已保存的备忘/笔记，不修改任何数据。
调用：用户问“我记过什么”“看一下备忘录”“我的笔记有哪些”时使用。
输入 task：可为空或写“查看我的备忘”，不要写待新增的备忘内容。
输出：备忘条目列表或空列表提示。
排除：新增备忘不要用本工具；设置提醒用 reminder_set；查询课表用 schedule_query。""",
    "keywords": ("备忘录", "备忘", "笔记", "便签", "记了什么", "记了啥", "我记的", "记过什么", "记的东西"),
    "exclude": ("添加", "新增", "加个", "加条", "加上", "删除", "删掉", "提醒"),
    "fn": memo_service.list_tool,
}

orchestrator.TOOLS["reminder_set"] = {
    "desc": """功能：创建到点提醒并写入数据库。
调用：用户明确说“提醒我/叫我/别忘/定个闹钟”，且提供可执行时间时使用。例：“明早8点提醒我交材料”。
输入 task：必须包含提醒时间和具体事项；时间可用绝对时间或明确相对时间，不能只写“待会儿”。
输出：创建结果、提醒内容和时间；失败时返回原因。
排除：查询提醒用 reminder_query；备忘用 memo_list；取消或标记完成提醒不要用本工具。""",
    "keywords": ("提醒我", "提醒", "设置提醒", "设个提醒", "定个提醒", "加个提醒", "要提醒", "提醒一下", "记个提醒",
                 "叫我", "喊我", "催我", "提醒自己", "闹钟", "叫醒", "记住", "别忘", "记着", "到点", "留心"),
    "exclude": ("有什么", "有哪些", "哪些", "查提醒", "我的提醒", "提醒列表", "提醒过", "多少提醒", "看提醒",
                "删除", "取消", "完成", "确认"),
    "fn": reminder_service.set_tool,
}

orchestrator.TOOLS["reminder_query"] = {
    "desc": """功能：查询用户已设置的提醒/待办，不修改任何提醒。
调用：用户问“我有哪些提醒”“提醒我什么”“看看待办”时使用。
输入 task：可为空或写“查询我的提醒”。
输出：提醒列表（时间、内容、完成状态）或空列表说明。
排除：创建提醒用 reminder_set；删除/完成提醒不要用本工具；课表查询用 schedule_query。""",
    "keywords": ("有什么提醒", "有哪些提醒", "查提醒", "我的提醒", "提醒列表", "提醒过什么", "多少提醒",
                 "该提醒", "提醒事项", "待办提醒", "提醒我什么", "看提醒", "提醒过我", "提醒记录", "提醒了吗"),
    "exclude": ("添加", "设置", "设个", "定个", "加个", "叫我", "喊我", "催我", "闹钟", "新建", "录入"),
    "fn": reminder_service.query_tool,
}

orchestrator.TOOLS["calendar_export"] = {
    "desc": """功能：导出课表订阅链接和提醒 ICS 文件，供系统日历使用。
调用：用户说“加到日历/订阅课表/导出日历/生成 ICS/同步到日历”时使用。
输入 task：写明要导出课表、提醒还是两者；无需提供文件内容。
输出：webcal 订阅链接和/或 ICS 下载链接。
排除：查询日程用 schedule_query；设置提醒用 reminder_set；取消或退订不要用本工具。""",
    "keywords": ("日历", "订阅", "ics", "ICS", "导出课表", "导出提醒", "加到日历", "加入日历",
                 "同步到日历", "日历文件", "订阅课表", "订阅提醒", "日历提醒"),
    "exclude": ("删除", "移除", "取消", "退订"),
    "fn": ics_service.calendar_export_tool,
}

orchestrator.TOOLS["doc_parse"] = {
    "desc": """功能：解析用户已上传或引用的文档并提取正文，支持 TXT/MD/CSV/PDF/Word/PPT/Excel 等。
调用：用户问“这个 PDF 写了什么”“总结一下这份文件”“读一下这个文档”时使用。
输入 task：必须说明要解析哪份引用文件，可附具体问题；文件必须在本次 refs 中。
输出：提取内容（截断展示）和可选问答结果；失败时返回原因。
排除：图片识别用 image_understand；联网搜索用 web_search；课表/提醒数据用对应工具。""",
    "keywords": ("解析", "读一下", "读这个", "读这篇", "总结这个", "总结一下这个", "写了什么", "写的什么",
                 "写的内容", "写了啥", "里面写了", "讲了什么", "讲的什么", "讲的是", "说的什么", "说的啥",
                 "内容是什么", "啥内容", "什么内容", "提取内容", "全文", "文件里", "文件内容", "这个文件",
                 "这份文件", "读文件", "帮我读",
                 "PDF", "pdf", "Word", "word", "PPT", "ppt", "论文", "文档", "课件"),
    "exclude": ("搜索", "搜一下", "帮我搜", "查一下", "查查", "官网", "网址", "新闻", "热点",
                "课表", "提醒", "备忘", "上传", "删除", "图片", "截图", "照片"),
    "fn": doc_parse.doc_parse_tool,
}

orchestrator.TOOLS["image_understand"] = {
    "desc": """功能：识别用户本次引用或上传的图片内容，支持普通描述和课表 OCR/VLM 抽取。
调用：只要本次对话引用/上传了图片，且请求涉及图片内容，就必须先调用本工具；包括“图里是什么”“识别这张截图”“把这张课表提取出来”，也包括“添加吧”“重新编写课程表”“写进课表”等未明说识别图片的简略指令。图片内容不会直接出现在消息里，本工具能读取本次 refs 中的原图；不要因为看不到图片内容就追问用户。
输入 task：说明图片相关问题（课表场景请写明“课表”），图片必须在本次 refs 中，不要传图片内容本身。
输出：识别答案、所用模型和图片名；课表抽取失败时带 uncertain 标记。
排除：生成图片用 image_gen；解析文档用 doc_parse；没有图片时不要调用。""",
    "keywords": ("图片里有什么", "图里", "图中", "看看这张图", "看一下这个图", "识别图片", "这是啥图",
                 "这是什么图", "截图", "图片", "照片", "画的是", "课表", "课程表", "添加吧", "重新编写"),
    "exclude": ("搜索", "搜一下", "帮我搜", "上传", "删除", "提醒", "备忘", "生成", "画一张"),
    "fn": image_understand.image_understand_tool,
}

orchestrator.TOOLS["web_search"] = {
    "desc": """功能：联网搜索实时或外部信息，如新闻、热点、官网、百科、天气。
调用：用户明确要求搜索，或问题依赖最新/外部资料且知识库无法覆盖时使用。例：“搜一下今天的天气”。
输入 task：写清搜索目标、时间或范围，避免只写关键词堆砌。
输出：检索结果与来源信息；失败时返回原因。
排除：校园知识库问题用 knowledge；课表/提醒/备忘/个人文件用对应工具；导航路线用 nav。""",
    "keywords": ("搜索", "搜一下", "搜下", "帮我搜", "全网", "网上查", "上网查", "查一下", "查查",
                 "新闻", "热点", "百科", "官网", "网址", "最新消息"),
    "exclude": ("课表", "提醒", "备忘", "笔记", "我的", "几节课", "有课", "没课",
                "导航", "路线", "怎么去", "怎么走"),
    "fn": web_search.search_tool,
}

orchestrator.TOOLS["code_gen"] = {
    "desc": """功能：生成完整代码文件并返回下载链接。
调用：用户明确要求写、生成或提供代码/脚本/程序/函数文件时使用。例：“写一个读取CSV并统计的Python脚本”。
输入 task：必须说明语言、功能、输入/输出要求；约束越具体越好。
输出：文件内容摘要与下载链接。
排除：解释、调试或修改已有代码不要调用；文档解析用 doc_parse；图片/搜索任务用对应工具。""",
    "keywords": ("写个代码", "写一段代码", "写段代码", "写代码", "帮我写代码", "生成代码",
                 "写个脚本", "写一个脚本", "帮我写个脚本", "帮我写脚本",
                 "写个程序", "写一个程序", "帮我写个程序",
                 "写个函数", "写一个函数", "写个类", "写一个类",
                 "生成一个文件", "给我生成个文件", "帮我生成代码",
                 "帮我生成一个", "给我生成一个", "生成一个Python", "生成一个python",
                 "一段Python", "一段python", "写一个Python", "写一个python",
                 "Python代码", "python代码", "Python程序", "python程序",
                 "Python脚本", "python脚本", "代码程序", "来一段代码", "给一段代码",
                 "写个main", "写一个main"),
    "exclude": ("解释", "讲讲", "讲解", "这段", "哪里错", "报错", "运行", "执行",
                "课表", "提醒", "备忘", "笔记", "图片", "照片", "验证码", "二维码"),
    "fn": code_gen.code_gen_tool,
}

orchestrator.TOOLS["nav"] = {
    "desc": """功能：校园或城市内导航与路线规划，返回距离、耗时、路线要点和打开地图的链接。
调用：用户问“怎么去逸夫楼”“从宿舍到图书馆怎么走”“这里离食堂多远”时使用。
输入 task：写清终点；支持“从A到B”显式起点，起点缺失时用已上报的实时位置或学校默认位置。
输出：路线摘要与高德导航链接；支持步行/骑行/公交/驾车，用户说“骑车/公交/开车”时按对应方式规划。
排除：校园制度/办事查询用 knowledge；实时新闻用 web_search；课表/提醒查询用对应工具。""",
    "keywords": ("怎么去", "怎么走", "怎么过去", "过去怎么", "导航", "路线", "带我去",
                 "如何去", "咋去", "咋走", "规划路线", "多远", "几公里",
                 "骑行", "骑车", "公交", "地铁", "开车", "驾车"),
    "exclude": ("课表", "提醒", "备忘", "笔记", "搜索", "搜一下", "解析", "图片", "删除", "取消"),
    "fn": nav_service.nav_tool,
}

orchestrator.TOOLS["image_gen"] = {
    "desc": """功能：根据文字描述生成图片并返回图片链接。
调用：用户要求“画一张/生成图片/做海报/logo/插画/头像”时使用。
输入 task：写清画面主体、风格、颜色、尺寸或用途；不要传入待识别图片。
输出：生成图片的 URL；失败时返回原因。
排除：识别已上传图片用 image_understand；生成代码用 code_gen；文档解析用 doc_parse。""",
    "keywords": ("画一张", "画个", "画一", "画幅", "帮我画", "来一张图", "生成图片", "生成一张",
                 "绘制", "画图", "画个图", "海报", "插画", "头像", "logo", "LOGO"),
    "exclude": ("识别", "看看", "看一下", "图里", "图片里", "图中", "什么图", "这是什么图",
                "删除", "上传", "解析", "描述"),
    "fn": image_gen.image_gen_tool,
}

orchestrator.TOOLS["knowledge"] = {
    "desc": """功能：检索安工大校园知识库及当前用户个人知识库，用 RAG 回答校园制度、设施、办事流程和个人知识条目。系统知识库被禁用时只查个人库。
调用：用户问校园生活/制度/设施（食堂、宿舍、奖学金、图书馆、校区等），或问题命中个人知识条目时使用。例：“奖学金怎么申请”“我的实验室规则是什么”。
输入 task：写清要查询的问题；个人知识无需提供内容，系统按 user_id 检索。
输出：基于检索片段生成的答案与命中条目；无相关内容时明确说明。
排除：课表/提醒/备忘增删改查用对应工具；实时新闻用 web_search；路线用 nav；图片/文档/代码任务用对应工具。""",
    "keywords": ("食堂", "好吃", "吃什么", "宿舍", "寝室", "奖学金", "助学金", "军训",
                 "报到", "开学要", "开学准备", "保研", "转专业", "校园跑", "体测",
                 "晚自习", "校医院", "快递", "校园卡", "热水", "断电", "断网",
                 "空调", "图书馆", "佳山", "秀山", "校区", "四六级", "理发",
                 "安工大", "安徽工业大学", "学费", "缴费", "证件照", "校园网"),
    "exclude": ("我的课表", "加课", "添加课程", "提醒", "备忘", "搜一下", "帮我搜",
                "新闻", "热点", "画一张", "识别", "写代码", "解析", "导航", "怎么去",
                "路线", "删除", "取消"),
    "fn": knowledge.knowledge_tool,
}

orchestrator.TOOLS["translation"] = {
    "desc": """功能：文本互译，支持中文/英文/日文/韩文/法文等语言。
调用：用户明确说“翻译/译成/用英语怎么说”时使用。
输入 task：必须包含待译文本和目标语言；不要翻译图片或文件。
输出：译文与所用模型信息。
排除：搜索用 web_search；文档解析用 doc_parse；代码生成用 code_gen；图片识别用 image_understand。""",
    "keywords": ("翻译", "译成", "译为", "译一下", "帮我译", "怎么用英语说", "怎么用英文说",
                 "用英语说", "用英文说", "中译英", "英译中"),
    "exclude": ("搜索", "搜一下", "新闻", "热点", "画一张", "识别", "写代码", "解析",
                "课表", "提醒", "备忘", "导航", "食堂", "宿舍"),
    "fn": translation.translation_tool,
}

TEXT_EXT = {"txt", "md", "csv", "json", "log"}
IMAGE_EXT = {"png", "jpg", "jpeg", "gif", "webp", "bmp"}
REF_MAX_CHARS = 4000   


def _build_ref_block(user: User, refs) -> str:
    parts = []
    for name in list(refs or [])[:5]:  
        got = upload_service.get_file_path(user.id, str(name))
        if not got["ok"]:
            parts.append(f"（引用失败：{name}，{got['message']}）")
            continue
        path = got["data"]["path"]
        ext = path.suffix.lower().lstrip(".")
        if ext in TEXT_EXT:
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")[:REF_MAX_CHARS]
                parts.append(f"【引用文件 {name}】\n{text}")
            except Exception:
                parts.append(f"（引用文件 {name} 读取失败）")
        elif ext in IMAGE_EXT:
            parts.append(prompts.P("agent_service.ref_image", name=name, ext=ext))
        else:
            parts.append(prompts.P("agent_service.ref_non_text", name=name, ext=ext))
    return "\n\n".join(parts)


def _build_user_block(db: Session, user_id: int, include_schedule: bool = True) -> str:
    # 用户实时数据快照：今日课表 + 未完成提醒，随每条消息注入上下文。
    # 为什么：模型不发起工具调用也能答"今天有什么课/下午有空吗"，省一轮 FC 延迟，
    # 离线兜底（关键词链）时模型同样能看到数据；写操作仍走工具，读快照只是参考。
    # 失败兜底：查库异常只降级为不注入，绝不阻断对话（白屏比缺数据可怕得多）。
    try:
        courses = schedule_service.today_courses(db, user_id).get("data") or []
    except Exception:
        courses = []
    if not include_schedule:
        courses = []   # 读图场景下只留提醒，今日课表快照不能冒充图片识别结果
    try:
        reminders = [r for r in (reminder_service.get_reminders(db, user_id)
                                 .get("data") or {}).get("reminders", []) if not r["is_done"]]
    except Exception:
        reminders = []
    lines = []
    if courses:
        weekday = datetime.now().isoweekday()
        rows = [f"第{c['start_slot']}-{c['end_slot']}节 {c['name']}"
                + (f" @{c['classroom']}" if c['classroom'] else "")
                + (f"（{c['teacher']}）" if c['teacher'] else "")
                for c in courses]
        lines.append(f"【今日课表（{schedule_service.WEEK_CN[weekday]}）】\n" + "\n".join(rows))
    if reminders:
        rows = [f"- {r['reminder_time'] or '未定时间'} {r['reminder_type']}" for r in reminders[:15]]
        lines.append("【未完成提醒】\n" + "\n".join(rows))
    if not lines:
        return ""
    return ("以下是该用户数据库中已有的个人数据快照（只读参考；若本次上传了图片，"
            "图片内容只以 image_understand 工具返回为准，禁止把这份快照当作图片识别结果；"
            "增删改仍需调用对应工具）：\n" + "\n\n".join(lines))


def chat(db: Session, user: User, utterance: str, context=None, refs=None, chat_id=None) -> dict:
    if not utterance or not utterance.strip():
        return {"ok": False, "message": "内容不能为空哦 (。•́︿•̀。) 想聊点什么呀？"}
    image_mode = orchestrator._need_forced_image(refs, utterance, [])
    user_block = _build_user_block(db, user.id, include_schedule=not image_mode)
    ref_block = _build_ref_block(user, refs)
    if user_block:
        ref_block = f"{user_block}\n\n{ref_block}" if ref_block else user_block
    ctx = list(context) if context else chat_history_service.recall_window(db, user.id)
    result = orchestrator.run(user.id, utterance.strip(), ctx, ref_block=ref_block, refs=list(refs or []))
    # 每次会话只写一行统计事件，写入前由 stats_service 查用户授权（默认全关，不勾不写）
    stats_service.record_chat_event(db, user.id, result.get("tool_calls"), result.get("provider", ""))
    if chat_id:
        # 带上 chat_id 才落库；页面记录与模型记忆同源（app.db/chat_message）
        chat_history_service.save_message(db, user.id, chat_id, "user", utterance.strip())
        chat_history_service.save_message(db, user.id, chat_id, "ai", result["answer"])
    return {"ok": True, "data": result}

def chat_stream(db: Session, user: User, utterance: str, refs=None, chat_id=None):
    # 流式对话：与 chat() 同一套 ref_block/记忆逻辑；消息实时落库 app.db/chat_message
    image_mode = orchestrator._need_forced_image(refs, utterance, [])
    user_block = _build_user_block(db, user.id, include_schedule=not image_mode)
    ref_block = _build_ref_block(user, refs)
    if user_block:
        ref_block = f"{user_block}\n\n{ref_block}" if ref_block else user_block
    ctx = chat_history_service.recall_window(db, user.id)   # 先取旧上下文再存本轮提问，模型不会重复看到当前问题
    if chat_id:
        chat_history_service.save_message(db, user.id, chat_id, "user", utterance.strip())
    answer, reasoning, provider = "", "", ""
    tool_calls = []
    try:
        for ev in orchestrator.run_stream(user.id, utterance.strip(), ctx,
                                          ref_block=ref_block, refs=list(refs or [])):
            yield ev
            if ev["type"] == "tools":
                for t in ev.get("tool_calls") or []:
                    tool_calls.append({"tool_name": t.get("tool_name", ""),
                                       "status": t.get("status", "")})
                    chat_history_service.save_message(
                        db, user.id, chat_id, "tool",
                        json.dumps(t.get("result"), ensure_ascii=False), tool=t.get("tool_name", ""))
            elif ev["type"] == "done":
                provider = ev.get("provider") or provider
                answer = ev.get("answer") or answer   # 工具直答兜底时以 done 事件里的最终回答为准
            elif ev["type"] == "content":
                answer += ev["delta"]
            elif ev["type"] == "reasoning":
                reasoning += ev["delta"]
    finally:
        # finally 保证客户端中途断开时已生成的部分也落库（GeneratorExit 同样走 finally）——断连不丢字，全靠它兜底 (。•́︿•̀。)
        if chat_id and (answer or reasoning):
            chat_history_service.save_message(db, user.id, chat_id, "ai", answer, reasoning=reasoning)
        stats_service.record_chat_event(db, user.id, tool_calls, provider)