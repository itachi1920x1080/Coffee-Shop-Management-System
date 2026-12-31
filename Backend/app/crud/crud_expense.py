from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.expense import Expense
from app.schemas.expense import ExpenseCreate, ExpenseUpdate
from app.services.sync_service import queue_sync_change, trigger_background_sync_if_local


def get_expense(db: Session, expense_id: int):
    return db.query(Expense).filter(Expense.id == expense_id).first()


def get_expenses(db: Session, skip: int = 0, limit: int = 100):
    return db.query(Expense).offset(skip).limit(limit).all()


def create_expense(db: Session, expense_in: ExpenseCreate):
    db_expense = Expense(**expense_in.model_dump())
    db.add(db_expense)
    db.flush()
    queue_sync_change(db, "expense", db_expense, operation="upsert")
    db.commit()
    db.refresh(db_expense)
    trigger_background_sync_if_local(db)
    return db_expense


def update_expense(db: Session, db_expense: Expense, expense_in: ExpenseUpdate):
    update_data = expense_in.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(db_expense, field, value)
    db_expense.updated_at = datetime.now(timezone.utc)
    db.add(db_expense)
    db.flush()
    queue_sync_change(db, "expense", db_expense, operation="upsert")
    db.commit()
    db.refresh(db_expense)
    trigger_background_sync_if_local(db)
    return db_expense


def delete_expense(db: Session, db_expense: Expense):
    queue_sync_change(db, "expense", db_expense, operation="delete")
    db.delete(db_expense)
    db.commit()
    trigger_background_sync_if_local(db)
    return db_expense
