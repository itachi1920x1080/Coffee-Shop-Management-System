from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.table import Table
from app.schemas.table import TableCreate, TableUpdate
from app.services.sync_service import queue_sync_change, trigger_background_sync_if_local


def get_table(db: Session, table_id: int):
    return db.query(Table).filter(Table.id == table_id).first()


def get_table_by_number(db: Session, number: str):
    return db.query(Table).filter(func.lower(Table.number) == number.strip().lower()).first()


def get_tables(db: Session, skip: int = 0, limit: int = 100):
    return (
        db.query(Table)
        .filter(Table.sync_status != "deleted")
        .offset(skip)
        .limit(limit)
        .all()
    )


def create_table(db: Session, table: TableCreate):
    table_data = table.model_dump()
    table_data["number"] = table_data["number"].strip()
    db_table = Table(**table_data)
    db.add(db_table)
    db.flush()
    queue_sync_change(db, "table", db_table, operation="upsert")
    db.commit()
    db.refresh(db_table)
    trigger_background_sync_if_local(db)
    return db_table


def update_table(db: Session, db_table: Table, table_in: TableUpdate):
    update_data = table_in.model_dump(exclude_unset=True)
    if update_data.get("number") is not None:
        update_data["number"] = update_data["number"].strip()
    for field, value in update_data.items():
        setattr(db_table, field, value)
    db_table.updated_at = datetime.now(timezone.utc)
    db.add(db_table)
    db.flush()
    queue_sync_change(db, "table", db_table, operation="upsert")
    db.commit()
    db.refresh(db_table)
    trigger_background_sync_if_local(db)
    return db_table


def delete_table(db: Session, db_table: Table):
    queue_sync_change(db, "table", db_table, operation="delete")
    db.delete(db_table)
    db.commit()
    trigger_background_sync_if_local(db)
    return db_table
