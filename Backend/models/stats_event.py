from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, Integer, String, Text

from Backend.database import Base


class StatsEvent(Base):
    """每次对话一行匿名统计事件：只存计数/分类，绝不存对话文本或任何可回溯内容。"""

    __tablename__ = "stats_event"

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    user_id = Column(Integer, index=True, nullable=False)   # 仅用于管理员聚合，前端不返回明细
    tools_used = Column(Text, default="[]", nullable=False)  # JSON 数组：[{"name":..., "status":...}]
    provider = Column(String(128), default="", nullable=False)
    kb_hit = Column(Boolean, nullable=True)          # 未开启搜索反馈共建时为 null
    search_fallback = Column(Boolean, nullable=True) # 未开启搜索反馈共建时为 null
    degraded = Column(Boolean, nullable=True)        # 未开启降级故障上报时为 null
    # 该行是否来自「匿名统计」授权：三项授权彼此独立，只有它为真才计入对话量/工具/模型分布
    stats_consented = Column(Boolean, default=False, nullable=False)
