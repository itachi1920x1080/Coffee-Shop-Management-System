from datetime import datetime, timezone
import uuid

from sqlalchemy import Column, DateTime, Integer, JSON, String, Text

from app.db.database import Base


def _utcnow():
    return datetime.now(timezone.utc)


def _uuid_str():
    return str(uuid.uuid4())


class SyncOutbox(Base):
    """Local transactional outbox tracking pending, synced, failed, and conflicted operations."""

    __tablename__ = "sync_outbox"

    id = Column(Integer, primary_key=True, index=True)
    uuid = Column(String(36), unique=True, index=True, nullable=False, default=_uuid_str)
    record_uuid = Column(String(36), index=True, nullable=False)
    entity_type = Column(String(50), index=True, nullable=False)
    local_id = Column(String(64), nullable=True)
    operation = Column(String(30), nullable=False, default="upsert")  # upsert, delete, stock_delta, order_checkout, order_cancel
    payload = Column(JSON, nullable=False, default=dict)
    status = Column(String(20), index=True, nullable=False, default="pending")  # pending, syncing, synced, failed, conflict
    retry_count = Column(Integer, nullable=False, default=0)
    last_error = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)
    synced_at = Column(DateTime(timezone=True), nullable=True)


class SyncConflict(Base):
    """Stores detected differences between local SQLite data and remote NeonDB data for manual resolution."""

    __tablename__ = "sync_conflicts"

    id = Column(Integer, primary_key=True, index=True)
    uuid = Column(String(36), unique=True, index=True, nullable=False, default=_uuid_str)
    entity_type = Column(String(50), index=True, nullable=False)
    entity_uuid = Column(String(36), index=True, nullable=False)
    local_id = Column(String(64), nullable=True)
    remote_id = Column(String(64), nullable=True)
    display_name = Column(String(255), nullable=False)
    local_data = Column(JSON, nullable=False, default=dict)
    remote_data = Column(JSON, nullable=False, default=dict)
    local_updated_at = Column(DateTime(timezone=True), nullable=True)
    remote_updated_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(String(30), index=True, nullable=False, default="open")  # open, resolved_local, resolved_remote
    resolution_note = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    resolved_at = Column(DateTime(timezone=True), nullable=True)


class SyncState(Base):
    """Tracks overall local-to-cloud synchronization health without storing secrets."""

    __tablename__ = "sync_state"

    key = Column(String(64), primary_key=True)
    status = Column(String(20), nullable=False, default="OFFLINE")  # ONLINE, OFFLINE, SYNCING, SYNC_ERROR
    is_online = Column(Integer, nullable=False, default=0)  # 1 or 0
    last_successful_sync_at = Column(DateTime(timezone=True), nullable=True)
    last_attempt_at = Column(DateTime(timezone=True), nullable=True)
    last_error = Column(Text, nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)


class SyncTombstone(Base):
    """Durable cloud event describing a record deleted by an offline client."""

    __tablename__ = "sync_tombstones"

    id = Column(Integer, primary_key=True)
    event_uuid = Column(String(36), unique=True, index=True, nullable=False)
    entity_type = Column(String(50), index=True, nullable=False)
    record_uuid = Column(String(36), index=True, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
