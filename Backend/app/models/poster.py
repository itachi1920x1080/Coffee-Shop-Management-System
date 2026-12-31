from sqlalchemy import Column, Integer, String, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from datetime import datetime, timezone
from app.db.database import Base

class ProductPoster(Base):
    __tablename__ = "product_posters"

    id = Column(Integer, primary_key=True, index=True)
    menu_id = Column(Integer, ForeignKey("menu.id", ondelete="CASCADE"), nullable=False)
    poster_path = Column(String(255), nullable=False)
    format = Column(String(50), default="square")
    prompt_used = Column(String(1000), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True) # ភ្ជាប់ទៅ Admin/Staff
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    menu = relationship("Menu")
