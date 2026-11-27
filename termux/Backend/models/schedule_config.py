from sqlalchemy import Column, Integer, String, Text

from Backend.database import Base


class UserScheduleConfig(Base):
    """用户级课表显示配置：作息时间、节次分组、显示字段。"""
    __tablename__ = "user_schedule_config"

    user_id = Column(Integer, primary_key=True)
    slot_times = Column(Text, default="[]")       # 12 项 [{"start":"08:00","end":"08:40"}, ...]
    group_mode = Column(String(16), default="2")  # 1/2/3/4/custom
    custom_groups = Column(Text, default="")       # 形如 "1-2,3-4,5-7,8-12"
    display = Column(Text, default="{}")           # {"teacher":true,"classroom":true,"slot":true,"time":true}
