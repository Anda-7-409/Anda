from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, Integer, Text

from Backend.database import Base


class UserModelConfig(Base):
    """用户级模型配置：每个账号独立保存启停、权重覆盖、自定义模型和 API Key。"""

    __tablename__ = "user_model_config"

    user_id = Column(Integer, primary_key=True)
    disabled_models = Column(Text, default="[]", nullable=False)
    weight_overrides = Column(Text, default="{}", nullable=False)
    custom_models = Column(Text, default="[]", nullable=False)
    api_keys = Column(Text, default="{}", nullable=False)
    probe_state = Column(Text, default="{}", nullable=False)
    calling_times = Column(Text, default="{}", nullable=False)
    probed_at = Column(DateTime, nullable=True)
    system_kb_enabled = Column(Boolean, default=True, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
