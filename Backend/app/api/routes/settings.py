from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_manager, get_current_user
from app.db.database import get_db
from app.models.user import User
from app.schemas.availability import (
    AvailabilitySettingsResponse,
    AvailabilitySettingsUpdate,
)
from app.services.availability_settings import (
    get_availability_setting_record,
    get_out_of_stock_display,
    set_out_of_stock_display,
)
from app.services.sync_service import queue_sync_change, trigger_background_sync_if_local

router = APIRouter()


@router.get("/availability", response_model=AvailabilitySettingsResponse)
def read_availability_settings(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    record = get_availability_setting_record(db)
    return {
        "out_of_stock_display": get_out_of_stock_display(db),
        "updated_at": record.updated_at if record else None,
    }


@router.put("/availability", response_model=AvailabilitySettingsResponse)
def update_availability_settings(
    setting_in: AvailabilitySettingsUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_manager),
):
    try:
        record = set_out_of_stock_display(db, setting_in.out_of_stock_display)
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(error)) from error
    queue_sync_change(db, "setting", record, operation="upsert")
    db.commit()
    db.refresh(record)
    trigger_background_sync_if_local(db)
    return {
        "out_of_stock_display": record.value,
        "updated_at": record.updated_at,
    }
