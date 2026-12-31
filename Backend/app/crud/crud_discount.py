from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models.category import Category
from app.models.discount import Discount
from app.models.discount_history import DiscountHistory
from app.models.menu import Menu
from app.schemas.discount import DiscountCreate
from app.services.sync_service import queue_sync_change, trigger_background_sync_if_local


def _effective_scope(discount: Discount | DiscountCreate) -> str:
    return discount.scope_type or discount.target_type


def get_discount(db: Session, discount_id: int) -> Discount | None:
    return (
        db.query(Discount)
        .options(
            joinedload(Discount.menu),
            selectinload(Discount.category_targets),
            selectinload(Discount.product_targets),
        )
        .filter(Discount.id == discount_id)
        .first()
    )


def get_discounts(db: Session, skip: int = 0, limit: int = 500) -> list[Discount]:
    return (
        db.query(Discount)
        .options(
            joinedload(Discount.menu),
            selectinload(Discount.category_targets),
            selectinload(Discount.product_targets),
        )
        .order_by(Discount.created_at.desc(), Discount.id.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )


def record_discount_history(db: Session, discount: Discount, event: str) -> None:
    scope = _effective_scope(discount)
    category_names = list(discount.category_names)
    product_names = list(discount.product_names)
    if scope == "categories":
        menu_name = ", ".join(category_names) or "Selected categories"
    elif scope == "products":
        menu_name = ", ".join(product_names) or "Selected products"
    else:
        menu_name = "All products"
    if discount.target_type == "seasonal":
        menu_name = f"Seasonal: {menu_name}"
    elif discount.target_type == "buy_x_get_y":
        menu_name = f"Buy {discount.buy_quantity}, get {discount.get_quantity}: {menu_name}"

    db.add(
        DiscountHistory(
            discount_id=discount.id,
            menu_id=discount.menu_id,
            menu_name=menu_name[:100],
            event=event,
            name=discount.name,
            discount_type=discount.discount_type,
            discount_value=discount.discount_value,
            discount_unit=discount.discount_unit,
            start_date=discount.start_date,
            end_date=discount.end_date,
            is_active=discount.is_active,
            description=discount.description,
            target_type=discount.target_type,
            scope_type=discount.scope_type,
            discount_code=discount.discount_code,
            category_names=category_names,
            product_names=product_names,
            minimum_purchase=discount.minimum_purchase,
            maximum_discount=discount.maximum_discount,
            buy_quantity=discount.buy_quantity,
            get_quantity=discount.get_quantity,
        )
    )


def get_discount_history(
    db: Session,
    menu_id: int | None = None,
    discount_id: int | None = None,
    limit: int = 100,
) -> list[DiscountHistory]:
    query = db.query(DiscountHistory)
    if menu_id is not None:
        query = query.filter(DiscountHistory.menu_id == menu_id)
    if discount_id is not None:
        query = query.filter(DiscountHistory.discount_id == discount_id)
    return (
        query.order_by(DiscountHistory.created_at.desc(), DiscountHistory.id.desc())
        .limit(limit)
        .all()
    )


def validate_discount(
    db: Session,
    discount_in: DiscountCreate,
    exclude_id: int | None = None,
) -> None:
    if discount_in.category_ids:
        existing_category_ids = set(
            db.query(Category.id)
            .filter(Category.id.in_(discount_in.category_ids))
            .all()
        )
        existing_category_ids = {category_id for (category_id,) in existing_category_ids}
        if existing_category_ids != set(discount_in.category_ids):
            raise ValueError("One or more selected categories do not exist.")

    if discount_in.menu_ids:
        existing_menu_ids = set(
            db.query(Menu.id)
            .filter(Menu.id.in_(discount_in.menu_ids))
            .all()
        )
        existing_menu_ids = {menu_id for (menu_id,) in existing_menu_ids}
        if existing_menu_ids != set(discount_in.menu_ids):
            raise ValueError("One or more selected products do not exist.")

    if discount_in.discount_code:
        code_query = db.query(Discount).filter(
            func.upper(Discount.discount_code) == discount_in.discount_code
        )
        if exclude_id is not None:
            code_query = code_query.filter(Discount.id != exclude_id)
        if code_query.first() is not None:
            raise ValueError("This discount code is already in use.")

    if discount_in.discount_unit == "fixed" and discount_in.target_type != "buy_x_get_y":
        scope = _effective_scope(discount_in)
        menus_query = db.query(Menu.price)
        if scope == "categories":
            menus_query = menus_query.filter(Menu.category_id.in_(discount_in.category_ids))
        elif scope == "products":
            menus_query = menus_query.filter(Menu.id.in_(discount_in.menu_ids))
        lowest_menu_price = menus_query.order_by(Menu.price.asc()).first()
        if (
            lowest_menu_price is not None
            and discount_in.discount_value > lowest_menu_price[0]
        ):
            raise ValueError("Discount cannot exceed the original drink price.")


def create_discount(db: Session, discount_in: DiscountCreate) -> Discount:
    validate_discount(db, discount_in)
    values = discount_in.model_dump(exclude={"category_ids", "menu_ids"})
    category_ids = discount_in.category_ids
    menu_ids = discount_in.menu_ids
    discount = Discount(**values)
    db.add(discount)
    db.flush()
    discount.category_targets = (
        db.query(Category).filter(Category.id.in_(category_ids)).all()
        if category_ids
        else []
    )
    discount.product_targets = (
        db.query(Menu).filter(Menu.id.in_(menu_ids)).all()
        if menu_ids
        else []
    )
    db.flush()
    record_discount_history(db, discount, "applied")
    queue_sync_change(db, "discount", discount, operation="upsert")
    db.commit()
    trigger_background_sync_if_local(db)
    return get_discount(db, discount.id)


def update_discount(
    db: Session,
    discount: Discount,
    discount_in: DiscountCreate,
) -> Discount:
    validate_discount(db, discount_in, exclude_id=discount.id)
    record_discount_history(db, discount, "updated_from")
    values = discount_in.model_dump(exclude={"category_ids", "menu_ids"})
    for field, value in values.items():
        setattr(discount, field, value)
    discount.category_targets = (
        db.query(Category).filter(Category.id.in_(discount_in.category_ids)).all()
        if discount_in.category_ids
        else []
    )
    discount.product_targets = (
        db.query(Menu).filter(Menu.id.in_(discount_in.menu_ids)).all()
        if discount_in.menu_ids
        else []
    )
    discount.updated_at = datetime.now(timezone.utc)
    db.flush()
    record_discount_history(db, discount, "updated")
    queue_sync_change(db, "discount", discount, operation="upsert")
    db.commit()
    trigger_background_sync_if_local(db)
    return get_discount(db, discount.id)


def set_discount_active(db: Session, discount: Discount, is_active: bool) -> Discount:
    if is_active:
        discount_in = DiscountCreate(
            name=discount.name,
            discount_type=discount.discount_type,
            menu_id=discount.menu_id,
            discount_value=discount.discount_value,
            discount_unit=discount.discount_unit,
            start_date=discount.start_date,
            end_date=discount.end_date,
            is_active=True,
            description=discount.description,
            target_type=discount.target_type,
            scope_type=discount.scope_type,
            category_ids=discount.category_ids,
            menu_ids=discount.menu_ids,
            discount_code=discount.discount_code,
            minimum_purchase=discount.minimum_purchase,
            maximum_discount=discount.maximum_discount,
            buy_quantity=discount.buy_quantity,
            get_quantity=discount.get_quantity,
        )
        validate_discount(db, discount_in, exclude_id=discount.id)
    if discount.is_active != is_active:
        discount.is_active = is_active
        discount.updated_at = datetime.now(timezone.utc)
        record_discount_history(db, discount, "activated" if is_active else "deactivated")
        queue_sync_change(db, "discount", discount, operation="upsert")
    db.commit()
    trigger_background_sync_if_local(db)
    return get_discount(db, discount.id)


def delete_discount(db: Session, discount: Discount) -> None:
    record_discount_history(db, discount, "removed")
    queue_sync_change(db, "discount", discount, operation="delete")
    db.delete(discount)
    db.commit()
    trigger_background_sync_if_local(db)
