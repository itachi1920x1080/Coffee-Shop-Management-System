from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.inventory import Inventory, InventoryLog
from app.models.stock_control import MenuRecipeItem, OrderInventoryDeduction
from app.schemas.inventory import InventoryCreate, InventoryUpdate
from app.services.sync_service import queue_sync_change, trigger_background_sync_if_local

EPSILON = 1e-9


def get_inventory_items(db: Session, skip: int = 0, limit: int = 100):
    return (
        db.query(Inventory)
        .filter(Inventory.sync_status != "deleted")
        .order_by(Inventory.id.asc())
        .offset(skip)
        .limit(limit)
        .all()
    )


def get_inventory_item(db: Session, item_id: int):
    return db.query(Inventory).filter(Inventory.id == item_id).first()


def create_inventory_item(db: Session, item: InventoryCreate):
    data = item.model_dump()
    if data["quantity"] < 0 or data["min_stock_level"] < 0:
        raise ValueError("Inventory quantity and minimum stock level cannot be negative.")
    now = datetime.now(timezone.utc)
    db_item = Inventory(**data, last_updated=now, updated_at=now)
    db.add(db_item)
    db.flush()
    queue_sync_change(db, "inventory", db_item, operation="upsert")
    db.commit()
    db.refresh(db_item)
    trigger_background_sync_if_local(db)
    return db_item


def update_inventory_item(db: Session, db_item: Inventory, item_in: InventoryUpdate):
    update_data = item_in.model_dump(exclude_unset=True)
    if "quantity" in update_data and update_data["quantity"] is not None and update_data["quantity"] < 0:
        raise ValueError("Inventory quantity cannot be negative.")
    if "min_stock_level" in update_data and update_data["min_stock_level"] is not None and update_data["min_stock_level"] < 0:
        raise ValueError("Minimum stock level cannot be negative.")

    now = datetime.now(timezone.utc)
    for key, value in update_data.items():
        setattr(db_item, key, value)
    db_item.last_updated = now
    db_item.updated_at = now
    db.add(db_item)
    db.flush()
    queue_sync_change(db, "inventory", db_item, operation="upsert")
    db.commit()
    db.refresh(db_item)
    trigger_background_sync_if_local(db)
    return db_item


def update_stock_level(
    db: Session,
    db_item: Inventory,
    amount: float,
    action: str,
    performed_by: str = "System",
):
    if amount <= 0:
        raise ValueError("Adjustment amount must be greater than zero.")

    previous_quantity = float(db_item.quantity or 0.0)
    if action == "add":
        new_quantity = round(previous_quantity + amount, 6)
    elif action == "deduct":
        if previous_quantity + EPSILON < amount:
            raise ValueError(
                f"Insufficient stock for {db_item.item_name}. "
                f"Available: {round(previous_quantity, 4)} {db_item.unit}."
            )
        new_quantity = round(max(0.0, previous_quantity - amount), 6)
        if new_quantity < EPSILON:
            new_quantity = 0.0
    else:
        raise ValueError("Action must be 'add' or 'deduct'.")

    now = datetime.now(timezone.utc)
    db_item.quantity = new_quantity
    db_item.last_updated = now
    db_item.updated_at = now
    db_item.sync_status = "pending"
    db.add(db_item)

    log_entry = InventoryLog(
        inventory_id=db_item.id,
        action=action,
        amount=round(amount, 6),
        previous_quantity=previous_quantity,
        new_quantity=new_quantity,
        performed_by=performed_by,
        created_at=now,
        sync_status="pending",
    )
    db.add(log_entry)
    db.flush()

    queue_sync_change(db, "inventory_log", log_entry, operation="stock_delta")
    db.commit()
    db.refresh(db_item)
    trigger_background_sync_if_local(db)
    return db_item


def get_inventory_logs(db: Session, item_id: int):
    return (
        db.query(InventoryLog)
        .filter(InventoryLog.inventory_id == item_id)
        .order_by(InventoryLog.created_at.desc(), InventoryLog.id.desc())
        .all()
    )


def delete_inventory_item(db: Session, db_item: Inventory):
    recipe_count = (
        db.query(MenuRecipeItem.id)
        .filter(MenuRecipeItem.inventory_id == db_item.id)
        .count()
    )
    if recipe_count > 0:
        raise ValueError(
            f"Cannot delete {db_item.item_name} because it is used in {recipe_count} product recipe(s)."
        )
    deduction_count = (
        db.query(OrderInventoryDeduction.id)
        .filter(OrderInventoryDeduction.inventory_id == db_item.id)
        .count()
    )
    if deduction_count > 0:
        raise ValueError(
            f"Cannot delete {db_item.item_name} because it is referenced by historical order deductions."
        )

    queue_sync_change(db, "inventory", db_item, operation="delete")
    db.delete(db_item)
    db.commit()
    trigger_background_sync_if_local(db)
    return db_item
