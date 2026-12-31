from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.workspace import Building, Floor, SofaArea
from app.schemas.workspace import SofaAreaCreate, SofaAreaUpdate
from app.services.sync_service import queue_sync_change, trigger_background_sync_if_local


def get_building(db: Session):
    return (
        db.query(Building)
        .filter(Building.sync_status != "deleted")
        .order_by(Building.id)
        .first()
    )


def get_floors(db: Session):
    return (
        db.query(Floor)
        .filter(Floor.sync_status != "deleted")
        .order_by(Floor.number)
        .all()
    )


def get_sofa_areas(db: Session):
    return (
        db.query(SofaArea)
        .filter(SofaArea.sync_status != "deleted")
        .order_by(SofaArea.id)
        .all()
    )


def get_sofa_area(db: Session, sofa_area_id: int):
    return db.query(SofaArea).filter(SofaArea.id == sofa_area_id).first()


def get_sofa_area_by_name(db: Session, name: str):
    return db.query(SofaArea).filter(func.lower(SofaArea.name) == name.strip().lower()).first()


def create_sofa_area(db: Session, sofa_area: SofaAreaCreate):
    sofa_data = sofa_area.model_dump()
    sofa_data["name"] = sofa_data["name"].strip()
    db_sofa_area = SofaArea(**sofa_data)
    db.add(db_sofa_area)
    db.flush()
    queue_sync_change(db, "sofa_area", db_sofa_area, operation="upsert")
    db.commit()
    db.refresh(db_sofa_area)
    trigger_background_sync_if_local(db)
    return db_sofa_area


def update_sofa_area(db: Session, db_sofa_area: SofaArea, sofa_area_in: SofaAreaUpdate):
    update_data = sofa_area_in.model_dump(exclude_unset=True)
    if update_data.get("name") is not None:
        update_data["name"] = update_data["name"].strip()
    for field, value in update_data.items():
        setattr(db_sofa_area, field, value)
    db_sofa_area.updated_at = datetime.now(timezone.utc)
    db.add(db_sofa_area)
    db.flush()
    queue_sync_change(db, "sofa_area", db_sofa_area, operation="upsert")
    db.commit()
    db.refresh(db_sofa_area)
    trigger_background_sync_if_local(db)
    return db_sofa_area


def delete_sofa_area(db: Session, db_sofa_area: SofaArea):
    queue_sync_change(db, "sofa_area", db_sofa_area, operation="delete")
    db.delete(db_sofa_area)
    db.commit()
    trigger_background_sync_if_local(db)
