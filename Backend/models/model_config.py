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
    cost_sensitivity = Column(Integer, default=0, nullable=False)  # 0~10，默认 0 不影响现有路由
    cost_survey_done = Column(Boolean, default=False, nullable=False)  # 成本问卷是否已询问/跳过
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
