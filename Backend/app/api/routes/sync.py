from typing import Annotated, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_manager, get_current_user
from app.core.config import settings
from app.db.database import get_db
from app.models.sync import SyncConflict, SyncOutbox
from app.models.user import User
from app.schemas.sync import (
    SyncConflictResolveRequest,
    SyncConflictResponse,
    SyncOutboxItemResponse,
    SyncRunResponse,
    SyncStatusResponse,
)
from app.services.sync_service import (
    get_sync_status_summary,
    refresh_connectivity_state,
    resolve_sync_conflict,
    run_sync,
)

router = APIRouter()


@router.get("/status", response_model=SyncStatusResponse)
def read_sync_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return get_sync_status_summary(db)


@router.post("/check-connection", response_model=SyncStatusResponse)
def check_connection(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    reachable, _ = refresh_connectivity_state(db)
    summary = get_sync_status_summary(db)
    if reachable and (summary["pending_count"] > 0 or summary["failed_count"] > 0):
        return run_sync(force_pull=True)["sync_status"]
    return summary


@router.post("/run", response_model=SyncRunResponse)
def trigger_sync(
    current_user: User = Depends(get_current_user),
):
    return run_sync(force_pull=True)


@router.get("/records", response_model=List[SyncOutboxItemResponse])
def read_sync_records(
    status_filter: Annotated[Optional[str], Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if settings.API_DATABASE_MODE == "postgres":
        return []
    query = db.query(SyncOutbox)
    if status_filter:
        query = query.filter(SyncOutbox.status == status_filter.strip().lower())
    return (
        query.order_by(SyncOutbox.updated_at.desc(), SyncOutbox.id.desc())
        .limit(limit)
        .all()
    )


@router.get("/conflicts", response_model=List[SyncConflictResponse])
def read_sync_conflicts(
    status_filter: Annotated[Optional[str], Query(alias="status")] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_manager),
):
    if settings.API_DATABASE_MODE == "postgres":
        return []
    query = db.query(SyncConflict)
    if status_filter:
        query = query.filter(SyncConflict.status == status_filter.strip().lower())
    return query.order_by(SyncConflict.created_at.desc(), SyncConflict.id.desc()).all()


@router.post("/conflicts/{conflict_id}/resolve", response_model=SyncConflictResponse)
def resolve_conflict(
    conflict_id: int,
    resolve_in: SyncConflictResolveRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_manager),
):
    try:
        return resolve_sync_conflict(
            db,
            conflict_id=conflict_id,
            strategy=resolve_in.strategy,
            resolution_note=resolve_in.resolution_note,
        )
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(error)) from error
    except RuntimeError as error:
        db.rollback()
        raise HTTPException(status_code=503, detail=str(error)) from error
