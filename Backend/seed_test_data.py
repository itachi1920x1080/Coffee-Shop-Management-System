import getpass
from math import ceil

from sqlalchemy import or_

from app.core.security import get_password_hash
from app.crud.crud_order import calculate_discount_amount
from app.db.database import SessionLocal, engine
from app.models.category import Category
from app.models.menu import Menu
from app.models.order import Order, OrderItem
from app.models.user import User
import app.models.booking  # Register the Booking relationship on Order.


STAFF_USERS = (
    ("admin", "admin@coffeeshop.com", "admin"),
    ("cashier", "cashier@coffeeshop.com", "cashier"),
    ("manager", "manager@coffeeshop.com", "manager"),
)
TEST_CATEGORY_NAME = "Test Items"
TEST_ITEM_COUNT = 100
TEST_ORDER_NUMBER = "TEST-ACTION-COLOR-001"


def main():
    host = engine.url.host
    if not host or not host.lower().endswith(".neon.tech"):
        raise SystemExit("Refusing to run: DATABASE_URL must point to a Neon host.")

    password = getpass.getpass("Password for all seeded staff accounts: ")
    confirmation = getpass.getpass("Confirm shared password: ")
    if not password or password != confirmation:
        raise SystemExit("Passwords are empty or do not match; no changes made.")

    print(
        f"Neon target: {host}\n"
        "This will add staff accounts, up to 100 test menu items, and one "
        "ACTION_COLOR test order. "
        "It will not delete or modify existing records or add customers."
    )
    if input("Continue? [y/N] ").strip().lower() != "y":
        print("No changes made.")
        return

    created_users = 0
    skipped_users = 0
    created_items = 0
    skipped_items = 0
    created_orders = 0
    skipped_orders = 0

    with SessionLocal() as db:
        with db.begin():
            category = (
                db.query(Category)
                .filter(Category.name == TEST_CATEGORY_NAME)
                .first()
            )
            if category is None:
                category = Category(
                    name=TEST_CATEGORY_NAME,
                    description="Generated menu entries for testing.",
                    status="Active",
                )
                db.add(category)
                db.flush()

            for username, email, role in STAFF_USERS:
                existing_user = (
                    db.query(User)
                    .filter(or_(User.username == username, User.email == email))
                    .first()
                )
                if existing_user:
                    skipped_users += 1
                    continue

                db.add(
                    User(
                        username=username,
                        email=email,
                        hashed_password=get_password_hash(password),
                        is_active=True,
                        role=role,
                    )
                )
                created_users += 1

            for item_number in range(1, TEST_ITEM_COUNT + 1):
                code = f"TEST-{item_number:03d}"
                if db.query(Menu.id).filter(Menu.code == code).first():
                    skipped_items += 1
                    continue

                db.add(
                    Menu(
                        code=code,
                        category_id=category.id,
                        name=f"Test Menu Item {item_number:03d}",
                        price=round(2.50 + ((item_number - 1) % 20) * 0.25, 2),
                        description="Generated test menu item.",
                        status=True,
                    )
                )
                created_items += 1

            db.flush()
            existing_order = (
                db.query(Order.id)
                .filter(Order.order_number == TEST_ORDER_NUMBER)
                .first()
            )
            if existing_order:
                skipped_orders += 1
            else:
                menu_item = (
                    db.query(Menu)
                    .filter(Menu.code == "TEST-001")
                    .first()
                )
                if menu_item is None:
                    raise RuntimeError("Could not find test menu item TEST-001.")
                if menu_item.price <= 0:
                    raise ValueError("Test menu item TEST-001 must have a positive price.")

                quantity = max(1, ceil(75.0 / menu_item.price))
                subtotal = round(menu_item.price * quantity, 2)
                promotion_code = "ACTION_COLOR"
                discount_amount = calculate_discount_amount(subtotal, promotion_code)
                db_order = Order(
                    order_number=TEST_ORDER_NUMBER,
                    promotion_code=promotion_code,
                    subtotal_amount=subtotal,
                    discount_amount=discount_amount,
                    total_amount=round(max(0.0, subtotal - discount_amount), 2),
                    status="Pending",
                )
                db.add(db_order)
                db.flush()
                db.add(
                    OrderItem(
                        order_id=db_order.id,
                        menu_id=menu_item.id,
                        quantity=quantity,
                        subtotal=subtotal,
                    )
                )
                created_orders += 1

    print(
        f"Seed complete. Staff accounts created: {created_users}, "
        f"skipped: {skipped_users}. Menu items created: {created_items}, "
        f"skipped: {skipped_items}. Test orders created: {created_orders}, "
        f"skipped: {skipped_orders}. No customer records were added."
    )


if __name__ == "__main__":
    main()
