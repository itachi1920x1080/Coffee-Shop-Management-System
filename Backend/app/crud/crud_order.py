from datetime import datetime, timezone
import uuid

from sqlalchemy.orm import Session, selectinload

from app.models.booking import Booking
from app.models.customer import Customer
from app.models.menu import Menu
from app.models.order import Order, OrderItem
from app.models.stock_control import MenuRecipeItem
from app.models.table import Table
from app.schemas.order import OrderCreate
from app.services.discount_service import (
    calculate_discount_amount as calculate_item_discount_amount,
    calculate_order_discounts,
    get_active_discount_map,
)
from app.services.inventory_service import (
    restore_inventory_for_order,
    validate_order_stock,
)
from app.services.sync_service import queue_sync_change, trigger_background_sync_if_local


def get_order(db: Session, order_id: int):
    return (
        db.query(Order)
        .options(selectinload(Order.items).selectinload(OrderItem.menu))
        .filter(Order.id == order_id)
        .first()
    )


def get_orders(db: Session, skip: int = 0, limit: int = 100):
    return (
        db.query(Order)
        .options(selectinload(Order.items).selectinload(OrderItem.menu))
        .order_by(Order.created_at.desc(), Order.id.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )


def calculate_discount_amount(subtotal: float, promotion_code: str | None) -> float:
    if promotion_code != "ACTION_COLOR":
        return 0.0
    return round(min(50.0, subtotal), 2)


def preview_order(db: Session, order_in: OrderCreate) -> dict:
    quantities_by_menu = {}
    for item in order_in.items:
        quantities_by_menu[item.menu_id] = (
            quantities_by_menu.get(item.menu_id, 0) + item.quantity
        )
    menu_ids = list(quantities_by_menu)
    menu_items = (
        db.query(Menu)
        .options(selectinload(Menu.recipe_items).selectinload(MenuRecipeItem.inventory))
        .filter(Menu.id.in_(menu_ids))
        .all()
        if menu_ids
        else []
    )
    menu_by_id = {menu.id: menu for menu in menu_items}
    if set(menu_ids) - menu_by_id.keys():
        raise ValueError("One or more menu items do not exist.")

    booking_total = 0.0
    if order_in.booking_id is not None:
        booking = db.query(Booking).filter(Booking.id == order_in.booking_id).first()
        if booking is None or booking.sync_status == "deleted" or booking.status == "Cancelled":
            raise ValueError("Booking is unavailable.")
        booking_total = float(booking.total_price or 0.0)

    gross_product_subtotal = round(
        sum(
            float(menu_by_id[menu_id].price) * quantity
            for menu_id, quantity in quantities_by_menu.items()
        ),
        2,
    )
    promotion = calculate_order_discounts(
        db,
        menu_by_id,
        quantities_by_menu,
        gross_product_subtotal,
        promotion_code=order_in.promotion_code,
        booking_total=booking_total,
    )
    lines = []
    for menu_id, quantity in quantities_by_menu.items():
        menu = menu_by_id[menu_id]
        subtotal = round(float(menu.price) * quantity, 2)
        applied = promotion["item_discounts"].get(menu_id, {})
        discount_amount = round(applied.get("discount_amount", 0.0), 2)
        lines.append(
            {
                "menu_id": menu_id,
                "name": menu.name,
                "quantity": quantity,
                "original_unit_price": round(float(menu.price), 2),
                "subtotal": subtotal,
                "discount_amount": discount_amount,
                "discount_name": applied.get("discount_name"),
                "discount_type": applied.get("discount_type"),
                "discount_value": applied.get("discount_value"),
                "discount_unit": applied.get("discount_unit"),
                "discounted_subtotal": round(max(0.0, subtotal - discount_amount), 2),
            }
        )
    subtotal_amount = round(gross_product_subtotal + booking_total, 2)
    item_discount_amount = round(
        sum(line["discount_amount"] for line in lines),
        2,
    )
    order_discount_amount = round(promotion["order_discount_amount"], 2)
    total_amount = round(
        max(0.0, subtotal_amount - item_discount_amount - order_discount_amount),
        2,
    )
    return {
        "subtotal_amount": subtotal_amount,
        "discount_amount": order_discount_amount,
        "item_discount_amount": item_discount_amount,
        "total_amount": total_amount,
        "promotion_code": promotion["promotion_code"],
        "promotion_name": promotion["promotion_name"],
        "items": lines,
        "booking_total": booking_total,
    }


def _apply_order_totals(order: Order) -> None:
    subtotal = sum(item.subtotal for item in order.items)
    item_discount_amount = sum(item.discount_amount or 0.0 for item in order.items)

    if order.booking_id and order.booking:
        subtotal += order.booking.total_price

    order.subtotal_amount = round(subtotal, 2)
    discounted_subtotal = max(0.0, order.subtotal_amount - item_discount_amount)
    if item_discount_amount and order.promotion_code == "ACTION_COLOR":
        raise ValueError("Drink discounts cannot be combined with order promotions.")
    order.discount_amount = calculate_discount_amount(discounted_subtotal, order.promotion_code)
    order.total_amount = round(
        max(0.0, discounted_subtotal - order.discount_amount),
        2,
    )


def recalculate_total(db: Session, order_id: int):
    order = get_order(db, order_id)
    _apply_order_totals(order)
    order.updated_at = datetime.now(timezone.utc)
    queue_sync_change(db, "order", order, operation="upsert")
    db.commit()
    db.refresh(order)
    trigger_background_sync_if_local(db)
    return order


def create_order(db: Session, order_in: OrderCreate):
    if order_in.idempotency_key:
        existing_order = (
            db.query(Order)
            .filter(Order.uuid == str(order_in.idempotency_key))
            .first()
        )
        if existing_order:
            return get_order(db, existing_order.id)

    if order_in.customer_id is not None:
        customer = db.query(Customer).filter(Customer.id == order_in.customer_id).first()
        if customer is None or customer.sync_status == "deleted":
            raise ValueError("Customer is unavailable and cannot be assigned to a new order.")
    if order_in.table_id is not None:
        table = db.query(Table).filter(Table.id == order_in.table_id).first()
        if table is None or table.sync_status == "deleted":
            raise ValueError("Table is unavailable and cannot be assigned to a new order.")

    pricing = preview_order(db, order_in)

    # Validate stock & product availability on backend before creating order
    quantities_by_menu = {
        line["menu_id"]: line["quantity"] for line in pricing["items"]
    }
    validate_order_stock(db, quantities_by_menu)

    order_num = f"ORD-{uuid.uuid4().hex[:8].upper()}"

    order_data = {
        "order_number": order_num,
        "table_id": order_in.table_id,
        "customer_id": order_in.customer_id,
        "booking_id": order_in.booking_id,
        "promotion_code": pricing["promotion_code"],
    }
    if order_in.idempotency_key:
        order_data["uuid"] = str(order_in.idempotency_key)
    db_order = Order(**order_data)
    db.add(db_order)
    db.flush()

    created_items: list[OrderItem] = []
    for item in pricing["items"]:
        order_item = OrderItem(
            order_id=db_order.id,
            menu_id=item["menu_id"],
            quantity=item["quantity"],
            subtotal=item["subtotal"],
            discount_amount=item["discount_amount"],
            discount_name=item["discount_name"],
            discount_type=item["discount_type"],
            discount_value=item["discount_value"],
            discount_unit=item["discount_unit"],
        )
        db.add(order_item)
        created_items.append(order_item)

    db.flush()
    _apply_order_totals(db_order)
    queue_sync_change(db, "order", db_order, operation="upsert")
    for order_item in created_items:
        queue_sync_change(db, "order_item", order_item, operation="upsert")

    db.commit()
    db.refresh(db_order)
    trigger_background_sync_if_local(db)
    return get_order(db, db_order.id)


def modify_order_item(db: Session, order_id: int, menu_id: int, quantity: int):
    order_item = (
        db.query(OrderItem)
        .filter(OrderItem.order_id == order_id, OrderItem.menu_id == menu_id)
        .first()
    )
    menu_item = db.query(Menu).filter(Menu.id == menu_id).first()
    order = get_order(db, order_id)

    if not menu_item:
        return None
    if not order:
        return None
    if order.status != "Pending":
        raise ValueError("Only pending orders can have their items modified.")

    if quantity <= 0:
        if order_item:
            queue_sync_change(db, "order_item", order_item, operation="delete")
            db.delete(order_item)
    else:
        # Validate resulting total stock requirement for the order
        resulting_quantities = {
            item.menu_id: item.quantity
            for item in order.items
            if item.menu_id != menu_id
        }
        resulting_quantities[menu_id] = quantity
        validate_order_stock(db, resulting_quantities)

        if order_item:
            old_quantity = order_item.quantity
            unit_subtotal = order_item.subtotal / old_quantity
            unit_discount = order_item.discount_amount / old_quantity
            order_item.quantity = quantity
            order_item.subtotal = round(unit_subtotal * quantity, 2)
            order_item.discount_amount = round(unit_discount * quantity, 2)
            db.add(order_item)
            db.flush()
            queue_sync_change(db, "order_item", order_item, operation="upsert")
        else:
            discount = get_active_discount_map(db, [menu_id]).get(menu_id)
            if discount and order.promotion_code:
                raise ValueError("Drink discounts cannot be combined with order promotions.")
            original_subtotal = round(menu_item.price * quantity, 2)
            line_discount = (
                round(
                    calculate_item_discount_amount(
                        menu_item.price,
                        discount.discount_value,
                        discount.discount_unit,
                    )
                    * quantity,
                    2,
                )
                if discount
                else 0.0
            )
            new_item = OrderItem(
                order_id=order_id,
                menu_id=menu_id,
                quantity=quantity,
                subtotal=original_subtotal,
                discount_amount=line_discount,
                discount_name=discount.name if discount else None,
                discount_type=discount.discount_type if discount else None,
                discount_value=discount.discount_value if discount else None,
                discount_unit=discount.discount_unit if discount else None,
            )
            db.add(new_item)
            db.flush()
            queue_sync_change(db, "order_item", new_item, operation="upsert")

    db.flush()
    db.refresh(order)
    _apply_order_totals(order)
    order.updated_at = datetime.now(timezone.utc)
    queue_sync_change(db, "order", order, operation="upsert")
    db.commit()
    db.refresh(order)
    trigger_background_sync_if_local(db)
    return get_order(db, order.id)


def cancel_order(db: Session, order_id: int, performed_by: str = "System") -> Order | None:
    order = get_order(db, order_id)
    if not order:
        return None
    if order.status == "Cancelled":
        return order

    restored_deductions, restore_logs = restore_inventory_for_order(
        db,
        order,
        performed_by=performed_by,
    )
    order.status = "Cancelled"
    order.updated_at = datetime.now(timezone.utc)
    db.add(order)

    if (
        order.booking_id
        and order.booking
        and order.booking.payment_note == "Paid together with coffee order"
    ):
        order.booking.payment_status = "Unpaid"
        order.booking.payment_note = "Coffee order cancelled"
        order.booking.updated_at = datetime.now(timezone.utc)
        db.add(order.booking)
        queue_sync_change(db, "booking", order.booking, operation="upsert")

    db.flush()
    for deduction in restored_deductions:
        queue_sync_change(db, "order_inventory_deduction", deduction, operation="upsert")
    for log_entry in restore_logs:
        queue_sync_change(db, "inventory_log", log_entry, operation="stock_delta")
    queue_sync_change(db, "order", order, operation="upsert")

    db.commit()
    trigger_background_sync_if_local(db)
    return get_order(db, order.id)
