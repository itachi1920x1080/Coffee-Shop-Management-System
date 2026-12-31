from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.db.database import Base
from app.models.category import Category
from app.models.inventory import Inventory
from app.models.menu import Menu
from app.models.order import Order, OrderItem
from app.models.stock_control import MenuRecipeItem, OrderInventoryDeduction
from app.services.inventory_service import deduct_inventory_for_order


def test_stale_sqlite_checkout_cannot_deduct_inventory_twice(tmp_path):
    database_path = tmp_path / "concurrent-checkout.sqlite"
    engine = create_engine(
        f"sqlite:///{database_path.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(engine)

    with Session(engine) as setup_db:
        category = Category(name="Coffee")
        ingredient = Inventory(
            item_name="Coffee Beans",
            category="Coffee",
            quantity=1.0,
            unit="kg",
            min_stock_level=0.1,
        )
        setup_db.add_all([category, ingredient])
        setup_db.flush()
        product = Menu(
            code="COFFEE-01",
            category_id=category.id,
            name="Coffee",
            price=3.0,
            status=True,
        )
        setup_db.add(product)
        setup_db.flush()
        setup_db.add(
            MenuRecipeItem(
                menu_id=product.id,
                inventory_id=ingredient.id,
                quantity_required=1.0,
            )
        )
        orders = []
        for order_number in ("ORDER-1", "ORDER-2"):
            order = Order(order_number=order_number, status="Pending")
            setup_db.add(order)
            setup_db.flush()
            setup_db.add(
                OrderItem(
                    order_id=order.id,
                    menu_id=product.id,
                    quantity=1,
                    subtotal=3.0,
                )
            )
            orders.append(order.id)
        setup_db.commit()
        ingredient_id = ingredient.id

    try:
        with Session(engine) as first_checkout, Session(engine) as stale_checkout:
            stale_order = stale_checkout.get(Order, orders[1])
            stale_checkout.query(Inventory).filter(Inventory.id == ingredient_id).one()

            first_order = first_checkout.get(Order, orders[0])
            deduct_inventory_for_order(first_checkout, first_order)
            first_checkout.commit()

            try:
                deduct_inventory_for_order(stale_checkout, stale_order)
                stale_checkout.commit()
                second_checkout_succeeded = True
            except (ValueError, OperationalError):
                stale_checkout.rollback()
                second_checkout_succeeded = False

        with Session(engine) as verify_db:
            stock = verify_db.get(Inventory, ingredient_id)
            stock_quantity = stock.quantity
            deductions = (
                verify_db.query(OrderInventoryDeduction)
                .filter(OrderInventoryDeduction.inventory_id == ingredient_id)
                .all()
            )

        assert second_checkout_succeeded is False
        assert stock_quantity == 0
        assert len(deductions) == 1
        assert all(deduction.order_id == orders[0] for deduction in deductions)
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()
