from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, Integer

from Backend.database import Base


class UserPrivacy(Base):
    """用户数据授权配置：默认全关，只有用户显式同意后才写入任何统计记录。"""

    __tablename__ = "user_privacy"

    user_id = Column(Integer, primary_key=True)
    allow_stats = Column(Boolean, default=False, nullable=False)
    allow_search_feedback = Column(Boolean, default=False, nullable=False)
    allow_degrade_report = Column(Boolean, default=False, nullable=False)
    guidance_mode = Column(Boolean, default=True, nullable=False)  # 答题引导模式，默认开启
    consent_at = Column(DateTime, nullable=True)   # 首次做出选择的时刻；为空表示尚未询问过
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
