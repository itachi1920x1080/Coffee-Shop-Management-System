from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Integer, JSON, String, text

from app.db.database import Base
from app.models.sync_mixin import SyncMetadataMixin


class User(SyncMetadataMixin, Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(50), unique=True, index=True, nullable=False)
    email = Column(String(100), unique=True, index=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    is_active = Column(Boolean, default=True)
    role = Column(String(20), default="cashier")  # (admin, cashier, manager)
    full_name = Column(String(100), nullable=True)
    phone = Column(String(30), nullable=True)
    profile_image = Column(String(255), nullable=True)
    joined_at = Column(
        DateTime(timezone=True),
        nullable=True,
        default=lambda: datetime.now(timezone.utc),
    )
    last_login = Column(DateTime(timezone=True), nullable=True)
    notification_preferences = Column(
        JSON,
        nullable=False,
        default=lambda: {"email": True, "in_app": True},
        server_default=text("'{}'"),
    )
    token_version = Column(Integer, nullable=False, default=0, server_default="0")
