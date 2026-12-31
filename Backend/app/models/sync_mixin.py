from datetime import datetime, timezone
import uuid

from sqlalchemy import Column, DateTime, String, text


def utcnow():
    return datetime.now(timezone.utc)


def new_uuid():
    return str(uuid.uuid4())


class SyncMetadataMixin:
    """Shared synchronization metadata columns for local/cloud replication."""

    uuid = Column(String(36), unique=True, index=True, nullable=True, default=new_uuid)
    updated_at = Column(
        DateTime(timezone=True),
        nullable=True,
        default=utcnow,
        onupdate=utcnow,
        server_default=text("CURRENT_TIMESTAMP"),
    )
    sync_status = Column(String(20), nullable=False, default="synced", server_default="synced")
    last_synced_at = Column(DateTime(timezone=True), nullable=True)
    last_synced_hash = Column(String(64), nullable=True)
