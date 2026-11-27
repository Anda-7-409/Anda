import json
import logging
from collections import Counter
from datetime import datetime, timedelta
from functools import lru_cache

from sqlalchemy.orm import Session

from Backend.config import Base_Dir
from Backend.models.stats_event import StatsEvent
from Backend.service import user_privacy_service

log = logging.getLogger("anda.stats")


@lru_cache(maxsize=1)
def _builtin_providers() -> frozenset:
    """内置 provider 白名单来自 AI/models.json；非白名单前缀一律按「自定义」脱敏。"""
    providers = {"demo", "offline"}   # 系统内置兜底标签，不算用户自定义模型
    try:
        data = json.loads((Base_Dir / "AI" / "models.json").read_text(encoding="utf-8"))
        providers.update(str(m.get("provider", "")).lower()
                         for m in data.get("models", []) if m.get("provider"))
    except Exception:
        log.warning("内置 provider 清单读取失败，统计展示将更保守地脱敏 (＞﹏＜)")
    return frozenset(providers)


@lru_cache(maxsize=1)
def _offline_model_ids() -> frozenset:
    try:
        data = json.loads((Base_Dir / "AI" / "models.json").read_text(encoding="utf-8"))
        return frozenset(str(m.get("model_id", "")) for m in data.get("models", [])
                         if m.get("ability_weights", {}).get("offline", 0) > 0)
    except Exception:
        return frozenset()


def mask_provider(provider: str) -> str:
    """provider 形如 'zhipu:glm-4.x'，只保留前缀；自定义模型的真实 id 绝不出统计页。"""
    prefix = (provider or "").split(":", 1)[0].strip().lower()
    if not prefix:
        return "未知"
    return prefix if prefix in _builtin_providers() else "自定义"


def _degrade_type(provider: str) -> str:
    """从最终 provider 判断降级类型；无降级返回空串。"""
    raw = (provider or "").strip().lower()
    if not raw or raw.startswith("offline:"):
        return "离线模型"
    if raw == "demo":
        return "演示兜底"
    model_id = raw.split(":", 1)[1] if ":" in raw else raw
    return "离线模型" if model_id in _offline_model_ids() else ""


def _is_system_kb_hit(call: dict) -> bool:
    """只统计系统知识库命中；个人知识库命中一律不采集（source=personal）。"""
    if call.get("tool_name") != "knowledge" or call.get("status") != "ok":
        return False
    result = call.get("result")
    if not isinstance(result, dict) or not result.get("ok"):
        return False
    hits = (result.get("data") or {}).get("hits") or []
    return any(isinstance(h, dict) and h.get("source") != "personal" for h in hits)


def record_chat_event(db: Session, user_id: int, tool_calls, provider: str) -> bool:
    """三项授权彼此独立：任意一项开启就写一行，各列只按对应授权填写。

    匿名统计只决定该行是否计入对话量/工具/模型分布；单独开启搜索反馈共建或
    降级故障上报时，仍会采集用户明确授权的那部分数据，不会再被静默忽略。
    """
    try:
        privacy = user_privacy_service.get_config(db, user_id)
        allow_stats = bool(privacy["allow_stats"])
        allow_search = bool(privacy["allow_search_feedback"])
        allow_degrade = bool(privacy["allow_degrade_report"])
        if not (allow_stats or allow_search or allow_degrade):
            return False
        calls = [t for t in (tool_calls or []) if isinstance(t, dict)]
        # 工具名与状态：匿名统计（Top5）或搜索反馈共建（判断是否命中/兜底）才需要
        tools_used = ([{"name": str(t.get("tool_name") or ""),
                        "status": str(t.get("status") or "")} for t in calls]
                      if (allow_stats or allow_search) else [])
        kb_hit = search_fallback = degraded = None
        if allow_search:
            kb_hit = any(_is_system_kb_hit(t) for t in calls)
            search_fallback = any(t.get("tool_name") == "web_search" for t in calls)
        if allow_degrade:
            degraded = bool(_degrade_type(provider))
        db.add(StatsEvent(
            user_id=user_id,
            tools_used=json.dumps(tools_used, ensure_ascii=False),
            provider=(provider or "")[:128] if (allow_stats or allow_degrade) else "",
            kb_hit=kb_hit,
            search_fallback=search_fallback,
            degraded=degraded,
            stats_consented=allow_stats,
        ))
        db.commit()
        return True
    except Exception:
        db.rollback()
        log.exception("统计事件写入失败 -> user_id=%s（不影响对话）(＞﹏＜)", user_id)
        return False


def summary(db: Session) -> dict:
    """五个只读聚合，不含任何明细或对话内容。"""
    since = datetime.utcnow() - timedelta(days=30)
    rows = db.query(StatsEvent).filter(StatsEvent.created_at >= since).all()
    # 只有勾选「匿名统计」的行才计入对话量/工具/模型分布；单独授权的行仍参与各自卡片
    stats_rows = [r for r in rows if r.stats_consented]

    daily_counts = Counter(r.created_at.date().isoformat() for r in stats_rows if r.created_at)
    today = datetime.utcnow().date()
    daily = [{"date": (today - timedelta(days=i)).isoformat(),
              "count": daily_counts.get((today - timedelta(days=i)).isoformat(), 0)}
             for i in range(29, -1, -1)]

    tool_counts = Counter()
    for row in stats_rows:
        try:
            tools = json.loads(row.tools_used or "[]")
        except (TypeError, ValueError):
            tools = []
        for tool in tools if isinstance(tools, list) else []:
            if isinstance(tool, dict) and tool.get("name"):
                tool_counts[str(tool["name"])] += 1
    top_tools = [{"name": name, "count": count}
                 for name, count in tool_counts.most_common(5)]

    provider_counts = Counter(mask_provider(r.provider) for r in stats_rows)
    providers = [{"provider": name, "count": count}
                 for name, count in provider_counts.most_common()]

    feedback_rows = [r for r in rows if r.kb_hit is not None or r.search_fallback is not None]
    kb_hits = sum(1 for r in feedback_rows if r.kb_hit)
    fallbacks = sum(1 for r in feedback_rows if r.search_fallback)
    knowledge = {
        "kb_hit_count": kb_hits,
        "search_fallback_count": fallbacks,
        "feedback_total": len(feedback_rows),
        "kb_hit_rate": round(kb_hits / len(feedback_rows) * 100, 1) if feedback_rows else 0,
    }

    degrade_counts = Counter(_degrade_type(r.provider) or "其他降级"
                             for r in rows if r.degraded)
    degraded = [{"type": name, "count": count}
                for name, count in degrade_counts.most_common()]

    return {
        "total": len(rows),
        "stats_total": len(stats_rows),
        "daily": daily,
        "top_tools": top_tools,
        "providers": providers,
        "knowledge": knowledge,
        "degraded": degraded,
        "degrade_total": sum(degrade_counts.values()),
    }
