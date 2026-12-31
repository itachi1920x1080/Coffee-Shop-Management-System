from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Float, Integer, String

from app.db.database import Base
from app.models.sync_mixin import SyncMetadataMixin


class Expense(SyncMetadataMixin, Base):
    __tablename__ = "expenses"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(100), nullable=False)
    amount = Column(Float, nullable=False)
    category = Column(String(50), nullable=False)
    description = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
