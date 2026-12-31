from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


ConnectionStatusType = Literal["ONLINE", "OFFLINE", "SYNCING", "SYNC_ERROR"]
SENSITIVE_CONFLICT_FIELDS = {
    "access_token",
    "api_key",
    "hashed_password",
    "password",
    "password_hash",
    "refresh_token",
    "secret_key",
}


def _redact_sensitive_conflict_data(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if str(key).casefold() in SENSITIVE_CONFLICT_FIELDS
            else _redact_sensitive_conflict_data(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_sensitive_conflict_data(item) for item in value]
    return value


class SyncOutboxItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    uuid: str
    record_uuid: str
    entity_type: str
    local_id: Optional[str] = None
    operation: str
    status: str
    retry_count: int
    last_error: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    synced_at: Optional[datetime] = None


class SyncConflictResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    uuid: str
    entity_type: str
    entity_uuid: str
    local_id: Optional[str] = None
    remote_id: Optional[str] = None
    display_name: str
    local_data: dict[str, Any] = Field(default_factory=dict)
    remote_data: dict[str, Any] = Field(default_factory=dict)
    local_updated_at: Optional[datetime] = None
    remote_updated_at: Optional[datetime] = None
    status: str
    resolution_note: Optional[str] = None
    created_at: datetime
    resolved_at: Optional[datetime] = None

    @field_validator("local_data", "remote_data", mode="before")
    @classmethod
    def redact_sensitive_data(cls, value: Any) -> Any:
        return _redact_sensitive_conflict_data(value)


class SyncConflictResolveRequest(BaseModel):
    strategy: Literal["keep_local", "use_cloud"]
    resolution_note: Optional[str] = None


class SyncStatusResponse(BaseModel):
    status: ConnectionStatusType
    is_online: bool
    cloud_configured: bool = True
    cloud_target: str = "NeonDB Cloud"
    local_storage: str = "SQLite Local"
    last_successful_sync_at: Optional[datetime] = None
    last_attempt_at: Optional[datetime] = None
    last_error: Optional[str] = None
    pending_count: int = 0
    synced_count: int = 0
    failed_count: int = 0
    conflict_count: int = 0


class SyncRunResponse(BaseModel):
    status: ConnectionStatusType
    pushed_count: int = 0
    pulled_count: int = 0
    failed_count: int = 0
    conflict_count: int = 0
    message: str
    sync_status: SyncStatusResponse
