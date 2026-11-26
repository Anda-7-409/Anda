# image_understand.py — 图片理解：vision 候选链逐个尝试 + 输出清洗校验 + 失败自动降级
# 契约（docs/refactoring.md 3.2）：refs 为文件名列表，messages 里放 base64 图片，走 model_router 视觉链
#
# 背景修复（docs/修复完善/修复视觉识别.md）：
#   DeepSeek-OCR 等纯 OCR 模型转录稀疏课表时丢弃空格子导致列坍缩（星期二的课显示在星期一），
#   现按模型类型发不同提示词（OCR=逐格转录 / VLM=按列提课 JSON），返回前统一清洗+列数校验，
#   校验不过自动滑到候选链下一个模型，全部失败才带着最后结果并标记 uncertain 交上游说明不确定性。
import base64
import logging
import re
import time
from pathlib import Path

from AI import model_router, prompts
from Backend.service import upload_service

log = logging.getLogger("anda.image_understand")

_MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
         ".gif": "image/gif", ".webp": "image/webp", ".bmp": "image/bmp"}

# 问题里命中这些词才走课表专用提示词/表格校验；普通"描述这张图"仍走原问题，不强行吐表格
_SCHEDULE_KEYS = ("课表", "表格", "课程", "星期", "节次", "教室", "schedule", "table")

_TR = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_TD = re.compile(r"<(td|th)[^>]*>(.*?)</\1>", re.S | re.I)


def _ref_name(ref) -> str:
    # refs 条目兼容 dict（{file_name|name|filename}）与纯文件名两种形态（历史遗留的两种姿势，都得伺候 (。•́︿•̀。)）
    if isinstance(ref, dict):
        return (ref.get("file_name") or ref.get("name") or ref.get("filename") or "").strip()
    return str(ref or "").strip()


def sanitize_ocr_output(text: str) -> str:
    # 1. 剥离 <table> 前的残片闭合标签（如 </img></p></td></tr></table> 与 ```html 围栏残渣）；
    #    正则字符类刻意排除中文，正文以中文开头时不会误伤
    text = re.sub(r"^(?:</?\w+>|\s|[^\u4e00-\u9fa5<|])*<table", "<table", text)
    # 2. 清理 <sup>/<sub>/<img>/<p>/<b>/<strong> 等内联垃圾标签（\b 防止 <pre> 被 <p> 误伤；保留其中文字）
    text = re.sub(r"</?(sup|sub|img|p|b|strong)\b[^>]*>", "", text, flags=re.I)
    # 3. 去掉 //数字 之类的角标残渣
    text = re.sub(r"//\d+", "", text)
    return text.strip()


def _empty_cell(inner: str) -> bool:
    # 格子内文剥掉 <br>/&nbsp;/空白后不剩字才算空——带内容的格子再多余也不能删（删了才是真坍缩）
    return not re.sub(r"<br\s*/?>|&nbsp;?|\s", "", inner, flags=re.I).strip()


def normalize_table_rows(html: str, n_header_cols: int) -> str:
    """每行裁剪到表头列数，去掉尾部多余的空 <td>（实测模型会多挂 1~2 个空格子导致列数不齐）"""
    out, last = [], 0
    for m in _TR.finditer(html):
        out.append(html[last:m.start()])
        cells = [(c.group(0), c.group(2)) for c in _TD.finditer(m.group(1))]  # (整格, 内文)
        if len(cells) > n_header_cols:
            kept = list(cells)
            while len(kept) > n_header_cols and _empty_cell(kept[-1][1]):
                kept.pop()
            out.append(f"<tr>{''.join(c[0] for c in kept)}</tr>")
        else:
            out.append(m.group(0))
        last = m.end()
    out.append(html[last:])
    return "".join(out)


def validate_table_alignment(text: str, n_header_cols: int) -> bool:
    # 逐行数格子：任何一行与表头列数不符即判失败（列坍缩/多挂空格都逃不掉）
    rows = _TR.findall(text)
    if not rows:
        return True  # 非 HTML 表格内容不校验
    return all(len(_TD.findall(r)) == n_header_cols for r in rows)


def _model_type(model_id: str) -> str:
    # OCR / VLM 判定：models.json 里配了 ocr 权重的是纯转录模型（DeepSeek-OCR、PaddleOCR-VL），其余按 VLM 对待
    try:
        w = model_router.model(model_id).get("ability_weights") or {}
    except KeyError:
        return "vlm"
    return "ocr" if w.get("ocr", 0) > 0 else "vlm"


def _prompt_for(mtype: str, question: str, schedule_mode: bool) -> str:
    # OCR 模型给逐格转录提示词，VLM 给按列提课 JSON 提示词（两套都禁左移、要求空格子保留）
    if not schedule_mode:
        return question
    key = "image_understand.ocr_transcribe" if mtype == "ocr" else "image_understand.vlm_schedule"
    return prompts.P(key)


def image_understand_tool(utterance="", user_id=None, refs=None, **_) -> dict:
    # 只认本次引用里的图片文件；没有图片直接拒绝（防模型幻觉"看到"了不存在的东西——它真能睁眼说瞎话 (＞﹏＜)）
    p = None
    for n in (_ref_name(r) for r in (refs or [])):
        if not n:
            continue
        info = upload_service.get_file_path(int(user_id), n) if user_id else {"ok": False}
        path = Path((info.get("data") or {}).get("path") or "")
        if path.suffix.lower() in _MIME and path.is_file():
            p = path
            break
    else:
        return {"ok": False, "error": "嗷！本次对话里没有可识别的图片，请先上传一张图片再问我"}

    b64 = base64.b64encode(p.read_bytes()).decode()
    mime = _MIME[p.suffix.lower()]
    question = (utterance or "").strip() or prompts.P("image_understand.default_question")
    schedule_mode = any(k in question for k in _SCHEDULE_KEYS)
    image_part = {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}

    last_answer, last_provider = "", ""
    # 候选链逐个尝试：调用失败/空响应/表格列数校验不过都自动降级下一个（列坍缩模型休想蒙混过关）
    for mid in model_router.chain("vision"):
        mtype = _model_type(mid)
        prompt = _prompt_for(mtype, question, schedule_mode)
        messages = [{"role": "user", "content": [image_part, {"type": "text", "text": prompt}]}]
        t0 = time.monotonic()
        try:
            res = model_router.chat_model(mid, messages)
        except Exception as e:
            log.warning("视觉候选失败 -> %s：%s（耗时 %.1fs），降级下一个候选 (＞﹏＜)",
                        mid, e, time.monotonic() - t0)
            continue
        if res is None:
            log.warning("视觉候选空响应 -> %s，降级下一个候选 (。•́︿•̀。)", mid)
            continue
        msg, provider = res
        answer = sanitize_ocr_output((msg or {}).get("content") or "")
        if not answer.strip():
            log.warning("视觉候选清洗后为空 -> %s，降级下一个候选 (。•́︿•̀。)", mid)
            continue
        rows = _TR.findall(answer)
        if schedule_mode and rows:
            ncols = len(_TD.findall(rows[0]))   # 表头列数以首行为准
            answer = normalize_table_rows(answer, ncols)
            if not validate_table_alignment(answer, ncols):
                log.warning("%s 输出校验失败（列坍缩/列数不齐，耗时 %.1fs），降级下一个候选 (＞﹏＜)",
                            mid, time.monotonic() - t0)
                last_answer, last_provider = answer, provider
                continue
        log.info("视觉模型命中且校验通过 -> %s（%s 提示词，耗时 %.1fs）ヾ(≧▽≦*)o",
                 mid, mtype, time.monotonic() - t0)
        return {"ok": True, "image": p.name, "provider": provider, "answer": answer}

    # 候选链全灭：返回最后一次结果（可能列不齐），uncertain 标记让上游模型向用户说明不确定性
    if last_answer:
        log.warning("视觉候选链全灭 -> 返回最后一次结果并标记 uncertain (´•̥ω•̥`)")
        return {"ok": True, "image": p.name, "provider": last_provider,
                "answer": last_answer, "uncertain": True}
    return {"ok": False, "error": "视觉模型暂时都不可用，请稍后再试"}
