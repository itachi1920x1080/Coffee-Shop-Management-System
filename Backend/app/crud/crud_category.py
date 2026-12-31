from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.category import Category
from app.models.menu import Menu
from app.models.order import OrderItem
from app.schemas.category import CategoryCreate, CategoryUpdate
from app.services.sync_service import queue_sync_change, trigger_background_sync_if_local


def get_category(db: Session, category_id: int):
    return db.query(Category).filter(Category.id == category_id).first()


def get_category_by_name(db: Session, name: str):
    return (
        db.query(Category)
        .filter(func.lower(Category.name) == name.strip().lower())
        .first()
    )


def get_categories(
    db: Session,
    skip: int = 0,
    limit: int = 100,
    search: str | None = None,
    status: str | None = None,
    include_archived: bool = True,
):
    query = db.query(Category)
    if not include_archived:
        query = query.filter(func.coalesce(Category.status, "Active") != "Archived")
    if status:
        query = query.filter(func.lower(func.coalesce(Category.status, "Active")) == status.strip().lower())
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        query = query.filter(
            Category.name.ilike(pattern) | func.coalesce(Category.description, "").ilike(pattern)
        )
    return query.order_by(Category.name.asc(), Category.id.asc()).offset(skip).limit(limit).all()


def get_category_stats(db: Session, category_ids: list[int]) -> dict[int, dict[str, int]]:
    if not category_ids:
        return {}

    product_rows = (
        db.query(Menu.category_id, Menu.status, func.count(Menu.id))
        .filter(Menu.category_id.in_(category_ids))
        .group_by(Menu.category_id, Menu.status)
        .all()
    )
    stats: dict[int, dict[str, int]] = {
        cat_id: {
            "product_count": 0,
            "active_product_count": 0,
            "order_reference_count": 0,
        }
        for cat_id in category_ids
    }
    for cat_id, menu_status, count in product_rows:
        entry = stats.setdefault(
            cat_id,
            {"product_count": 0, "active_product_count": 0, "order_reference_count": 0},
        )
        entry["product_count"] += int(count)
        if menu_status:
            entry["active_product_count"] += int(count)

    order_rows = (
        db.query(Menu.category_id, func.count(OrderItem.id))
        .join(OrderItem, OrderItem.menu_id == Menu.id)
        .filter(Menu.category_id.in_(category_ids))
        .group_by(Menu.category_id)
        .all()
    )
    for cat_id, order_count in order_rows:
        stats[cat_id]["order_reference_count"] = int(order_count)

    return stats


def create_category(db: Session, category: CategoryCreate):
    data = category.model_dump()
    data["name"] = data["name"].strip()
    data["status"] = data.get("status") or "Active"
    db_category = Category(**data)
    db.add(db_category)
    db.flush()
    queue_sync_change(db, "category", db_category, operation="upsert")
    db.commit()
    db.refresh(db_category)
    trigger_background_sync_if_local(db)
    return db_category


def update_category(db: Session, db_category: Category, category_in: CategoryUpdate):
    update_data = category_in.model_dump(exclude_unset=True)
    if update_data.get("name") is not None:
        update_data["name"] = update_data["name"].strip()
    for field, value in update_data.items():
        setattr(db_category, field, value)
    db_category.updated_at = datetime.now(timezone.utc)
    db.add(db_category)
    db.flush()
    queue_sync_change(db, "category", db_category, operation="upsert")
    db.commit()
    db.refresh(db_category)
    trigger_background_sync_if_local(db)
    return db_category


def archive_category(db: Session, db_category: Category) -> Category:
    db_category.status = "Archived"
    db_category.updated_at = datetime.now(timezone.utc)
    db.add(db_category)
    db.flush()
    queue_sync_change(db, "category", db_category, operation="upsert")
    db.commit()
    db.refresh(db_category)
    trigger_background_sync_if_local(db)
    return db_category


def restore_category(db: Session, db_category: Category) -> Category:
    db_category.status = "Active"
    db_category.updated_at = datetime.now(timezone.utc)
    db.add(db_category)
    db.flush()
    queue_sync_change(db, "category", db_category, operation="upsert")
    db.commit()
    db.refresh(db_category)
    trigger_background_sync_if_local(db)
    return db_category


def move_category_products(
    db: Session,
    source_category: Category,
    target_category_id: int,
    commit: bool = True,
) -> int:
    if source_category.id == target_category_id:
        raise ValueError("Choose a different destination category.")

    target_category = get_category(db, target_category_id)
    if not target_category:
        raise ValueError("Destination category not found.")
    if (target_category.status or "Active") == "Archived":
        raise ValueError("Cannot move products into an archived category.")

    menus = db.query(Menu).filter(Menu.category_id == source_category.id).all()
    now = datetime.now(timezone.utc)
    for item in menus:
        item.category_id = target_category.id
        item.updated_at = now
        db.add(item)
        db.flush()
        queue_sync_change(db, "menu", item, operation="upsert")

    if commit:
        db.commit()
        trigger_background_sync_if_local(db)
    return len(menus)


def delete_category(
    db: Session,
    db_category: Category,
    move_to_category_id: int | None = None,
):
    if move_to_category_id is not None:
        move_category_products(db, db_category, move_to_category_id, commit=False)

    product_count = db.query(Menu.id).filter(Menu.category_id == db_category.id).count()
    if product_count > 0:
        raise ValueError(
            f"This category contains {product_count} product(s). "
            "Move its products to another category or archive it instead."
        )

    queue_sync_change(db, "category", db_category, operation="delete")
    db.delete(db_category)
    db.commit()
    trigger_background_sync_if_local(db)
    return db_category
