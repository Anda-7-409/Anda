from datetime import datetime

from sqlalchemy import Column, DateTime, Integer, Text

from Backend.database import Base


class UserToolConfig(Base):
    """用户级技能工具配置：默认技能启停与自定义技能定义。"""

    __tablename__ = "user_tool_config"

    user_id = Column(Integer, primary_key=True)
    disabled_tools = Column(Text, default="[]", nullable=False)
    custom_tools = Column(Text, default="[]", nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
