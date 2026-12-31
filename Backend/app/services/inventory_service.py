from datetime import datetime, timezone
import math

from sqlalchemy import case, func, update
from sqlalchemy.orm import Session, selectinload

from app.models.inventory import Inventory, InventoryLog
from app.models.menu import Menu
from app.models.order import Order
from app.models.stock_control import MenuRecipeItem, OrderInventoryDeduction
from app.schemas.availability import RecipeItemInput

EPSILON = 1e-9


def _utcnow():
    return datetime.now(timezone.utc)


def _possible_units(stock_qty: float, required_qty: float) -> int:
    if required_qty <= 0:
        return 0
    if stock_qty + EPSILON < required_qty:
        return 0
    return max(0, int(math.floor((stock_qty + EPSILON) / required_qty)))


def compute_menu_availability(menu: Menu) -> dict:
    """Compute live stock and availability metadata for a menu item from its recipe and inventory."""
    recipes = list(getattr(menu, "recipe_items", []) or [])
    serialized_recipes = []

    for recipe in recipes:
        inv = recipe.inventory
        if inv is None:
            continue
        possible = _possible_units(float(inv.quantity or 0.0), float(recipe.quantity_required))
        is_insufficient = possible < 1
        is_low = (not is_insufficient) and (
            float(inv.quantity or 0.0) <= float(inv.min_stock_level or 0.0) + EPSILON
        )
        serialized_recipes.append(
            {
                "id": recipe.id,
                "menu_id": recipe.menu_id,
                "inventory_id": inv.id,
                "inventory_name": inv.item_name,
                "unit": inv.unit,
                "current_stock": round(float(inv.quantity or 0.0), 4),
                "min_stock_level": round(float(inv.min_stock_level or 0.0), 4),
                "quantity_required": round(float(recipe.quantity_required), 4),
                "possible_servings": possible,
                "is_low_stock": is_low,
                "is_insufficient": is_insufficient,
            }
        )

    is_enabled = bool(menu.status)

    if not serialized_recipes:
        if not is_enabled:
            return {
                "stock_status": "unavailable",
                "availability_status": "unavailable",
                "is_available": False,
                "available_quantity": 0,
                "low_stock_ingredients": [],
                "out_of_stock_ingredients": [],
                "recipe_items": [],
            }
        return {
            "stock_status": "in_stock",
            "availability_status": "available",
            "is_available": True,
            "available_quantity": None,
            "low_stock_ingredients": [],
            "out_of_stock_ingredients": [],
            "recipe_items": [],
        }

    min_servings = min(item["possible_servings"] for item in serialized_recipes)
    out_of_stock_ingredients = [
        item["inventory_name"] for item in serialized_recipes if item["is_insufficient"]
    ]
    low_stock_ingredients = [
        item["inventory_name"] for item in serialized_recipes if item["is_low_stock"]
    ]

    if not is_enabled:
        stock_status = (
            "out_of_stock"
            if out_of_stock_ingredients
            else "low_stock"
            if low_stock_ingredients
            else "unavailable"
        )
        return {
            "stock_status": stock_status,
            "availability_status": "unavailable",
            "is_available": False,
            "available_quantity": min_servings,
            "low_stock_ingredients": low_stock_ingredients,
            "out_of_stock_ingredients": out_of_stock_ingredients,
            "recipe_items": serialized_recipes,
        }

    if out_of_stock_ingredients:
        return {
            "stock_status": "out_of_stock",
            "availability_status": "out_of_stock",
            "is_available": False,
            "available_quantity": 0,
            "low_stock_ingredients": low_stock_ingredients,
            "out_of_stock_ingredients": out_of_stock_ingredients,
            "recipe_items": serialized_recipes,
        }

    if low_stock_ingredients:
        return {
            "stock_status": "low_stock",
            "availability_status": "low_stock",
            "is_available": True,
            "available_quantity": min_servings,
            "low_stock_ingredients": low_stock_ingredients,
            "out_of_stock_ingredients": [],
            "recipe_items": serialized_recipes,
        }

    return {
        "stock_status": "in_stock",
        "availability_status": "available",
        "is_available": True,
        "available_quantity": min_servings,
        "low_stock_ingredients": [],
        "out_of_stock_ingredients": [],
        "recipe_items": serialized_recipes,
    }


def compute_inventory_stock_status(item: Inventory) -> str:
    qty = float(item.quantity or 0.0)
    min_level = float(item.min_stock_level or 0.0)
    if qty <= EPSILON:
        return "out_of_stock"
    if qty <= min_level + EPSILON:
        return "low_stock"
    return "available"


def validate_order_stock(
    db: Session,
    quantities_by_menu: dict[int, int],
    menu_by_id: dict[int, Menu] | None = None,
) -> dict[int, float]:
    """
    Validate product availability and combined recipe ingredient requirements.
    Returns aggregated {inventory_id: total_quantity_required}.
    """
    if not quantities_by_menu:
        return {}

    if menu_by_id is None:
        menus = (
            db.query(Menu)
            .options(selectinload(Menu.recipe_items).selectinload(MenuRecipeItem.inventory))
            .filter(Menu.id.in_(list(quantities_by_menu)))
            .all()
        )
        menu_by_id = {m.id: m for m in menus}

    required_by_inventory: dict[int, float] = {}
    products_per_inventory: dict[int, list[str]] = {}

    for menu_id, qty in quantities_by_menu.items():
        if qty <= 0:
            continue
        menu = menu_by_id.get(menu_id)
        if menu is None:
            raise ValueError("One or more menu items do not exist.")
        if (
            not bool(menu.status)
            or getattr(menu, "sync_status", None) == "deleted"
            or (
                menu.category is not None
                and (
                    getattr(menu.category, "sync_status", None) == "deleted"
                    or menu.category.status == "Archived"
                )
            )
        ):
            raise ValueError(f"{menu.name} is currently unavailable and cannot be ordered.")

        recipes = (
            list(menu.recipe_items)
            if getattr(menu, "recipe_items", None) is not None
            else db.query(MenuRecipeItem).filter(MenuRecipeItem.menu_id == menu_id).all()
        )
        for recipe in recipes:
            if getattr(recipe, "sync_status", None) == "deleted":
                raise ValueError(f"{menu.name} is currently unavailable and cannot be ordered.")
            inv_id = recipe.inventory_id
            needed = float(recipe.quantity_required) * qty
            required_by_inventory[inv_id] = round(
                required_by_inventory.get(inv_id, 0.0) + needed, 6
            )
            products_per_inventory.setdefault(inv_id, [])
            if menu.name not in products_per_inventory[inv_id]:
                products_per_inventory[inv_id].append(menu.name)

    if not required_by_inventory:
        return {}

    inventories = (
        db.query(Inventory)
        .filter(Inventory.id.in_(list(required_by_inventory)))
        .all()
    )
    inv_by_id = {inv.id: inv for inv in inventories}

    for inv_id, needed_qty in required_by_inventory.items():
        inv = inv_by_id.get(inv_id)
        if inv is None:
            raise ValueError("An ingredient required for this order is missing from inventory.")
        available_qty = float(inv.quantity or 0.0)
        if available_qty + EPSILON < needed_qty:
            product_names = ", ".join(products_per_inventory.get(inv_id, []))
            raise ValueError(
                f"{product_names} is out of stock (insufficient {inv.item_name}: "
                f"need {round(needed_qty, 4)} {inv.unit}, have {round(available_qty, 4)} {inv.unit})."
            )

    return required_by_inventory


def deduct_inventory_for_order(
    db: Session,
    order: Order,
    performed_by: str = "System",
) -> tuple[list[OrderInventoryDeduction], list[InventoryLog]]:
    """
    Idempotently deduct inventory for an order using `order_inventory_deductions`.
    Prevents double-deduction and negative inventory.
    """
    existing_active = (
        db.query(OrderInventoryDeduction)
        .filter(
            OrderInventoryDeduction.order_id == order.id,
            OrderInventoryDeduction.restored.is_(False),
        )
        .all()
    )
    if existing_active:
        return existing_active, []

    quantities_by_menu: dict[int, int] = {}
    for item in order.items:
        if item.quantity > 0:
            quantities_by_menu[item.menu_id] = (
                quantities_by_menu.get(item.menu_id, 0) + item.quantity
            )

    required_by_inventory = validate_order_stock(db, quantities_by_menu)
    if not required_by_inventory:
        return [], []

    query = db.query(Inventory).filter(Inventory.id.in_(list(required_by_inventory)))
    bind = db.get_bind()
    if bind is not None and bind.dialect.name != "sqlite":
        query = query.with_for_update()

    inventories = query.all()
    inv_by_id = {inv.id: inv for inv in inventories}

    # Re-validate after row lock
    for inv_id, needed_qty in required_by_inventory.items():
        inv = inv_by_id.get(inv_id)
        if inv is None or float(inv.quantity or 0.0) + EPSILON < needed_qty:
            name = inv.item_name if inv else f"#{inv_id}"
            unit = inv.unit if inv else ""
            have = round(float(inv.quantity or 0.0), 4) if inv else 0
            raise ValueError(
                f"Insufficient stock for {name}: need {round(needed_qty, 4)} {unit}, have {have} {unit}."
            )

    now = _utcnow()
    deductions: list[OrderInventoryDeduction] = []
    logs: list[InventoryLog] = []

    for inv_id, needed_qty in required_by_inventory.items():
        inv = inv_by_id[inv_id]
        remaining_quantity = func.coalesce(Inventory.quantity, 0.0) - needed_qty
        result = db.execute(
            update(Inventory)
            .where(
                Inventory.id == inv.id,
                func.coalesce(Inventory.quantity, 0.0) + EPSILON >= needed_qty,
            )
            .values(
                quantity=case(
                    (remaining_quantity <= EPSILON, 0.0),
                    else_=remaining_quantity,
                ),
                last_updated=now,
                updated_at=now,
                sync_status="pending",
            )
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            db.refresh(inv)
            have = round(float(inv.quantity or 0.0), 4)
            raise ValueError(
                f"Insufficient stock for {inv.item_name}: "
                f"need {round(needed_qty, 4)} {inv.unit}, have {have} {inv.unit}."
            )

        db.refresh(inv)
        new_qty = float(inv.quantity or 0.0)
        prev_qty = round(new_qty + needed_qty, 6)

        log_entry = InventoryLog(
            inventory_id=inv.id,
            action="deduct",
            amount=round(needed_qty, 6),
            previous_quantity=prev_qty,
            new_quantity=new_qty,
            performed_by=f"{performed_by} ({order.order_number})",
            created_at=now,
            sync_status="pending",
        )
        db.add(log_entry)
        logs.append(log_entry)

        # Reuse restored record if an order was previously restored and re-processed
        existing_row = (
            db.query(OrderInventoryDeduction)
            .filter(
                OrderInventoryDeduction.order_id == order.id,
                OrderInventoryDeduction.inventory_id == inv.id,
            )
            .first()
        )
        if existing_row:
            existing_row.quantity_deducted = round(needed_qty, 6)
            existing_row.restored = False
            existing_row.restored_at = None
            existing_row.updated_at = now
            existing_row.sync_status = "pending"
            deduction = existing_row
        else:
            deduction = OrderInventoryDeduction(
                order_id=order.id,
                inventory_id=inv.id,
                quantity_deducted=round(needed_qty, 6),
                restored=False,
                created_at=now,
                updated_at=now,
                sync_status="pending",
            )
        db.add(deduction)
        deductions.append(deduction)

    db.flush()
    return deductions, logs


def restore_inventory_for_order(
    db: Session,
    order: Order,
    performed_by: str = "System",
) -> tuple[list[OrderInventoryDeduction], list[InventoryLog]]:
    """
    Idempotently restore previously deducted inventory when an order is cancelled.
    """
    active_deductions = (
        db.query(OrderInventoryDeduction)
        .filter(
            OrderInventoryDeduction.order_id == order.id,
            OrderInventoryDeduction.restored.is_(False),
        )
        .all()
    )
    if not active_deductions:
        return [], []

    inv_ids = [d.inventory_id for d in active_deductions]
    query = db.query(Inventory).filter(Inventory.id.in_(inv_ids))
    bind = db.get_bind()
    if bind is not None and bind.dialect.name != "sqlite":
        query = query.with_for_update()

    inv_by_id = {inv.id: inv for inv in query.all()}
    now = _utcnow()
    restored_rows: list[OrderInventoryDeduction] = []
    logs: list[InventoryLog] = []

    for deduction in active_deductions:
        inv = inv_by_id.get(deduction.inventory_id)
        if inv is None:
            continue
        prev_qty = float(inv.quantity or 0.0)
        new_qty = round(prev_qty + float(deduction.quantity_deducted), 6)
        inv.quantity = new_qty
        inv.last_updated = now
        inv.updated_at = now
        inv.sync_status = "pending"
        db.add(inv)

        deduction.restored = True
        deduction.restored_at = now
        deduction.updated_at = now
        deduction.sync_status = "pending"
        db.add(deduction)
        restored_rows.append(deduction)

        log_entry = InventoryLog(
            inventory_id=inv.id,
            action="restore",
            amount=round(float(deduction.quantity_deducted), 6),
            previous_quantity=prev_qty,
            new_quantity=new_qty,
            performed_by=f"{performed_by} (Cancel {order.order_number})",
            created_at=now,
            sync_status="pending",
        )
        db.add(log_entry)
        logs.append(log_entry)

    db.flush()
    return restored_rows, logs


def replace_menu_recipe(
    db: Session,
    menu: Menu,
    items: list[RecipeItemInput],
) -> list[MenuRecipeItem]:
    seen_inventory_ids: set[int] = set()
    for item in items:
        if item.inventory_id in seen_inventory_ids:
            raise ValueError("Duplicate ingredients are not allowed in a product recipe.")
        seen_inventory_ids.add(item.inventory_id)

    if seen_inventory_ids:
        existing_ids = {
            inv_id
            for (inv_id,) in db.query(Inventory.id)
            .filter(Inventory.id.in_(seen_inventory_ids))
            .all()
        }
        if existing_ids != seen_inventory_ids:
            raise ValueError("One or more selected ingredients do not exist in inventory.")

    db.query(MenuRecipeItem).filter(MenuRecipeItem.menu_id == menu.id).delete()
    db.flush()

    now = _utcnow()
    created: list[MenuRecipeItem] = []
    for item in items:
        row = MenuRecipeItem(
            menu_id=menu.id,
            inventory_id=item.inventory_id,
            quantity_required=float(item.quantity_required),
            updated_at=now,
            sync_status="pending",
        )
        db.add(row)
        created.append(row)
    db.flush()
    db.refresh(menu)
    return created


def get_inventory_usage_summary(
    db: Session,
    inventory_ids: list[int],
) -> tuple[dict[int, list[dict]], dict[int, float]]:
    if not inventory_ids:
        return {}, {}

    recipe_rows = (
        db.query(MenuRecipeItem, Menu.name)
        .join(Menu, Menu.id == MenuRecipeItem.menu_id)
        .filter(MenuRecipeItem.inventory_id.in_(inventory_ids))
        .order_by(Menu.name.asc())
        .all()
    )
    usage_by_inv: dict[int, list[dict]] = {}
    for recipe, menu_name in recipe_rows:
        usage_by_inv.setdefault(recipe.inventory_id, []).append(
            {
                "menu_id": recipe.menu_id,
                "menu_name": menu_name,
                "quantity_required": round(float(recipe.quantity_required), 4),
            }
        )

    deduction_rows = (
        db.query(
            InventoryLog.inventory_id,
            func.coalesce(func.sum(InventoryLog.amount), 0.0),
        )
        .filter(
            InventoryLog.inventory_id.in_(inventory_ids),
            InventoryLog.action == "deduct",
        )
        .group_by(InventoryLog.inventory_id)
        .all()
    )
    deducted_by_inv = {
        inv_id: round(float(total or 0.0), 4) for inv_id, total in deduction_rows
    }
    return usage_by_inv, deducted_by_inv
