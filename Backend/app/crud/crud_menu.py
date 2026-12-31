import logging
from datetime import date, datetime, timezone

from sqlalchemy.orm import Session, selectinload

from app.crud.crud_discount import record_discount_history, validate_discount
from app.models.discount import Discount
from app.models.menu import Menu
from app.models.stock_control import MenuRecipeItem
from app.schemas.discount import DiscountCreate
from app.schemas.menu import MenuCreate, MenuUpdate
from app.services.discount_service import discount_targets_menu
from app.services.inventory_service import replace_menu_recipe
from app.services.sync_service import queue_sync_change, trigger_background_sync_if_local

logger = logging.getLogger(__name__)
MENU_DIAGNOSTIC_IDS = {41, 80, 81}


def validate_menu_price_against_discounts(
    db: Session,
    price: float,
    menu_id: int | None = None,
    category_id: int | None = None,
) -> None:
    discounts = (
        db.query(Discount)
        .options(
            selectinload(Discount.category_targets),
            selectinload(Discount.product_targets),
        )
        .filter(
            Discount.is_active.is_(True),
            Discount.discount_unit == "fixed",
            Discount.end_date >= date.today(),
        )
        .all()
    )
    for discount in discounts:
        targets_menu = discount_targets_menu(
            discount,
            menu_id if menu_id is not None else -1,
            category_id if category_id is not None else -1,
        )
        if targets_menu and discount.discount_value > price:
            raise ValueError("Discount cannot exceed the original drink price.")


def get_menu(db: Session, menu_id: int):
    diagnostic = menu_id in MENU_DIAGNOSTIC_IDS
    if diagnostic:
        bind = db.get_bind()
        logger.info(
            "[MENU DEBUG] dialect=%s database=%s requested_id=%s",
            bind.dialect.name,
            bind.url.database,
            menu_id,
        )

    menu = (
        db.query(Menu)
        .options(
            selectinload(Menu.category),
            selectinload(Menu.recipe_items).selectinload(MenuRecipeItem.inventory),
        )
        .filter(Menu.id == menu_id)
        .first()
    )
    if diagnostic:
        if menu is None:
            logger.info("[MENU DEBUG] menu_id=%s not found", menu_id)
        else:
            logger.info(
                "[MENU DEBUG] returned_id=%s uuid=%s code=%s category_id=%s",
                menu.id,
                menu.uuid,
                menu.code,
                menu.category_id,
            )
    return menu


def get_menu_by_uuid(db: Session, menu_uuid: str):
    return (
        db.query(Menu)
        .options(
            selectinload(Menu.category),
            selectinload(Menu.recipe_items).selectinload(MenuRecipeItem.inventory),
        )
        .filter(Menu.uuid == menu_uuid)
        .first()
    )


def get_menu_by_code(db: Session, code: str):
    return db.query(Menu).filter(Menu.code == code).first()


def get_menus(
    db: Session,
    skip: int = 0,
    limit: int = 100,
    search: str | None = None,
    category_id: int | None = None,
):
    query = db.query(Menu).options(
        selectinload(Menu.category),
        selectinload(Menu.recipe_items).selectinload(MenuRecipeItem.inventory),
    )
    if category_id is not None:
        query = query.filter(Menu.category_id == category_id)
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        query = query.filter(Menu.name.ilike(pattern) | Menu.code.ilike(pattern))
    return query.order_by(Menu.id.asc()).offset(skip).limit(limit).all()


def _sync_replace_recipe(db: Session, db_menu: Menu, recipe_items) -> None:
    old_items = (
        db.query(MenuRecipeItem)
        .filter(MenuRecipeItem.menu_id == db_menu.id)
        .all()
    )
    for old in old_items:
        queue_sync_change(db, "menu_recipe", old, operation="delete")
    created = replace_menu_recipe(db, db_menu, recipe_items)
    for item in created:
        queue_sync_change(db, "menu_recipe", item, operation="upsert")


def create_menu(db: Session, menu: MenuCreate):
    validate_menu_price_against_discounts(
        db,
        menu.price,
        category_id=menu.category_id,
    )
    db_menu = Menu(**menu.model_dump(exclude={"introductory_discount", "recipe_items"}))
    db.add(db_menu)
    db.flush()

    if menu.recipe_items is not None:
        _sync_replace_recipe(db, db_menu, menu.recipe_items)

    if menu.introductory_discount is not None:
        discount_in = DiscountCreate(
            **menu.introductory_discount.model_dump(),
            discount_type="new_drink",
            menu_id=db_menu.id,
        )
        validate_discount(db, discount_in)
        discount = Discount(
            **discount_in.model_dump(exclude={"category_ids", "menu_ids"})
        )
        db.add(discount)
        db.flush()
        discount.product_targets = [db_menu]
        db.flush()
        record_discount_history(db, discount, "applied")
        queue_sync_change(db, "discount", discount, operation="upsert")

    queue_sync_change(db, "menu", db_menu, operation="upsert")
    db.commit()
    db.refresh(db_menu)
    trigger_background_sync_if_local(db)
    return get_menu(db, db_menu.id)


def update_menu(db: Session, db_menu: Menu, menu_in: MenuUpdate):
    update_data = menu_in.model_dump(exclude_unset=True, exclude={"recipe_items"})
    if (
        ("price" in update_data and update_data["price"] is not None)
        or ("category_id" in update_data and update_data["category_id"] is not None)
    ):
        validate_menu_price_against_discounts(
            db,
            update_data.get("price", db_menu.price),
            menu_id=db_menu.id,
            category_id=update_data.get("category_id", db_menu.category_id),
        )

    for field, value in update_data.items():
        setattr(db_menu, field, value)
    db_menu.updated_at = datetime.now(timezone.utc)
    db.add(db_menu)
    db.flush()

    if menu_in.recipe_items is not None:
        _sync_replace_recipe(db, db_menu, menu_in.recipe_items)

    queue_sync_change(db, "menu", db_menu, operation="upsert")
    db.commit()
    db.refresh(db_menu)
    trigger_background_sync_if_local(db)
    return get_menu(db, db_menu.id)


def update_menu_recipe(db: Session, db_menu: Menu, recipe_items):
    _sync_replace_recipe(db, db_menu, recipe_items)
    db.commit()
    trigger_background_sync_if_local(db)
    return get_menu(db, db_menu.id)


def update_menu_image(db: Session, db_menu: Menu, image_path: str):
    db_menu.image = image_path
    db_menu.updated_at = datetime.now(timezone.utc)
    db.add(db_menu)
    db.flush()
    queue_sync_change(db, "menu", db_menu, operation="upsert")
    db.commit()
    db.refresh(db_menu)
    trigger_background_sync_if_local(db)
    return get_menu(db, db_menu.id)


def delete_menu(db: Session, db_menu: Menu):
    from app.models.poster import ProductPoster

    for recipe in list(db_menu.recipe_items or []):
        queue_sync_change(db, "menu_recipe", recipe, operation="delete")
    queue_sync_change(db, "menu", db_menu, operation="delete")
    db.query(ProductPoster).filter(ProductPoster.menu_id == db_menu.id).delete()

    db.delete(db_menu)
    db.commit()
    trigger_background_sync_if_local(db)
    return db_menu
