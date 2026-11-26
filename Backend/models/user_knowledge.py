from datetime import datetime

from sqlalchemy import Column, DateTime, Integer, String, Text

from Backend.database import Base


class UserKnowledgeEntry(Base):
    """用户自建知识条目：每个账号独立保存，向量化后用于个性化检索。"""

    __tablename__ = "user_knowledge_entry"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, index=True, nullable=False)
    title = Column(String(128), nullable=False)
    content = Column(Text, nullable=False)
    embedding = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
