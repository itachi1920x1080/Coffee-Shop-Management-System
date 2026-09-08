from sqlalchemy import Column, Integer, String, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from datetime import datetime, timezone
from app.db.database import Base

class RecommendationLog(Base):
    __tablename__ = "recommendation_logs"

    id = Column(Integer, primary_key=True, index=True)
    customer_id = Column(Integer, nullable=True)           # អតិថិជនណាដែលត្រូវបានណែនាំ
    menu_id = Column(Integer, ForeignKey("menu.id"))       # មុខម្ហូបណាដែលបានចុច
    action = Column(String(50), nullable=False)            # ប្រភេទសកម្មភាព: 'click' ឬ 'order'
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    menu = relationship("Menu")