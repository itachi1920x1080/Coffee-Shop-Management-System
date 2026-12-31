from datetime import date, timedelta
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes import category as category_routes
from app.api.routes import inventory as inventory_routes
from app.api.routes import menu as menu_routes
from app.api.routes import order as order_routes
from app.api.routes import payment as payment_routes
from app.api.routes import settings as settings_routes
from app.api.deps import get_current_manager
from app.db.database import Base
from app.models import (  # noqa: F401
    booking,
    category,
    customer,
    discount,
    discount_history,
    expense,
    inventory,
    menu,
    order,
    payment,
    poster,
    recommendation_log,
    stock_control,
    sync,
    table,
    user,
    user_activity,
    workspace,
)
from app.schemas.availability import (
    AvailabilitySettingsUpdate,
    MenuRecipeUpdate,
    RecipeItemInput,
)
from app.schemas.category import (
    CategoryCreate,
    CategoryMoveProductsRequest,
    CategoryUpdate,
)
from app.schemas.inventory import InventoryCreate, InventoryStockUpdate
from app.schemas.menu import MenuCreate, MenuUpdate
from app.schemas.order import OrderCreate, OrderItemCreate
from app.schemas.payment import PaymentCreate
from app.services.inventory_service import deduct_inventory_for_order


@pytest.fixture
def stock_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        yield db
    Base.metadata.drop_all(engine)
    engine.dispose()


def _manager_user():
    return SimpleNamespace(id=1, username="manager1", role="manager", is_active=True)


def _admin_user():
    return SimpleNamespace(id=2, username="admin1", role="admin", is_active=True)


def _cashier_user():
    return SimpleNamespace(id=3, username="cashier1", role="cashier", is_active=True)


def test_category_crud_archive_move_and_historical_order_preservation(stock_db):
    db = stock_db
    manager = _manager_user()

    # Role protection: cashier cannot manage categories
    with pytest.raises(HTTPException) as err:
        get_current_manager(_cashier_user())
    assert err.value.status_code == 403

    # 1. Create categories
    hot = category_routes.create_category(
        CategoryCreate(name="Hot Coffee", description="Fresh espresso", icon="☕"),
        db=db,
        current_user=manager,
    )
    iced = category_routes.create_category(
        CategoryCreate(name="Iced Coffee", description="Chilled espresso", icon="🧊"),
        db=db,
        current_user=manager,
    )
    empty_cat = category_routes.create_category(
        CategoryCreate(name="Seasonal Temp", description="Temporary"),
        db=db,
        current_user=manager,
    )

    # 2. Edit category + search
    updated_iced = category_routes.update_category(
        iced.id,
        CategoryUpdate(description="Cold coffee drinks", icon="❄️"),
        db=db,
        current_user=manager,
    )
    assert updated_iced.description == "Cold coffee drinks"
    assert updated_iced.icon == "❄️"

    searched = category_routes.read_categories(
        search="iced",
        db=db,
        current_user=_cashier_user(),
    )
    assert [c.name for c in searched] == ["Iced Coffee"]

    # 3. Delete an empty category succeeds
    category_routes.delete_category(empty_cat.id, db=db, current_user=manager)
    assert category_routes.crud_category.get_category(db, empty_cat.id) is None

    # Create a product in Iced Coffee and place an order referencing it
    iced_latte = menu.Menu(
        code="ICE-LAT-01",
        category_id=iced.id,
        name="Iced Latte",
        price=3.5,
        status=True,
    )
    db.add(iced_latte)
    db.commit()
    db.refresh(iced_latte)

    created_order = order_routes.create_order(
        OrderCreate(items=[OrderItemCreate(menu_id=iced_latte.id, quantity=1)]),
        db=db,
        current_user=_cashier_user(),
    )
    assert created_order.total_amount == 3.5

    # 4. Delete a category containing products is blocked (409) without deleting products
    with pytest.raises(HTTPException) as delete_err:
        category_routes.delete_category(iced.id, db=db, current_user=manager)
    assert delete_err.value.status_code == 409
    assert db.query(menu.Menu).filter(menu.Menu.id == iced_latte.id).first() is not None

    # 5. Archive a category preserves products and historical orders
    archived = category_routes.archive_category(iced.id, db=db, current_user=manager)
    assert archived.status == "Archived"
    assert archived.product_count == 1
    assert archived.order_reference_count == 1
    assert archived.can_delete is False

    active_only = category_routes.read_categories(
        include_archived=False,
        db=db,
        current_user=_cashier_user(),
    )
    assert [c.name for c in active_only] == ["Hot Coffee"]

    # Restore and move products to Hot Coffee, then safely delete Iced Coffee while preserving order history
    category_routes.restore_category(iced.id, db=db, current_user=manager)
    moved = category_routes.move_category_products(
        iced.id,
        CategoryMoveProductsRequest(target_category_id=hot.id),
        db=db,
        current_user=manager,
    )
    assert moved["moved_count"] == 1
    category_routes.delete_category(iced.id, db=db, current_user=manager)

    assert db.query(menu.Menu).filter(menu.Menu.id == iced_latte.id).one().category_id == hot.id
    preserved_order = order_routes.read_order(created_order.id, db=db, current_user=_cashier_user())
    assert preserved_order.items[0].menu_id == iced_latte.id


def test_recipe_based_stock_availability_display_and_order_lifecycle(stock_db):
    db = stock_db
    manager = _manager_user()
    cashier = _cashier_user()

    coffee_cat = category_routes.create_category(
        CategoryCreate(name="Hot Coffee"),
        db=db,
        current_user=manager,
    )
    tea_cat = category_routes.create_category(
        CategoryCreate(name="Tea & Matcha"),
        db=db,
        current_user=manager,
    )

    # Ingredients: different products use different ingredients and quantities
    beans = inventory_routes.create_inventory_item(
        InventoryCreate(
            item_name="Arabica Beans",
            category="Coffee Beans",
            quantity=1.0,
            unit="kg",
            min_stock_level=0.3,
        ),
        db=db,
        current_user=manager,
    )
    milk = inventory_routes.create_inventory_item(
        InventoryCreate(
            item_name="Fresh Milk",
            category="Dairy",
            quantity=1.0,
            unit="L",
            min_stock_level=0.5,
        ),
        db=db,
        current_user=manager,
    )
    matcha = inventory_routes.create_inventory_item(
        InventoryCreate(
            item_name="Matcha Powder",
            category="Tea",
            quantity=0.05,
            unit="kg",
            min_stock_level=0.02,
        ),
        db=db,
        current_user=manager,
    )

    latte = menu.Menu(
        code="LAT-01",
        category_id=coffee_cat.id,
        name="Latte",
        price=3.0,
        status=True,
    )
    matcha_latte = menu.Menu(
        code="MAT-01",
        category_id=tea_cat.id,
        name="Matcha Latte",
        price=4.0,
        status=True,
    )
    db.add_all([latte, matcha_latte])
    db.commit()
    db.refresh(latte)
    db.refresh(matcha_latte)

    # Latte: 0.05 kg beans + 0.25 L milk -> floor(1/0.05)=20, floor(1/0.25)=4 -> 4 available
    menu_routes.update_menu_recipe(
        latte.id,
        MenuRecipeUpdate(
            items=[
                RecipeItemInput(inventory_id=beans.id, quantity_required=0.05),
                RecipeItemInput(inventory_id=milk.id, quantity_required=0.25),
            ]
        ),
        db=db,
        current_user=manager,
    )
    # Matcha Latte: 0.03 kg matcha + 0.25 L milk -> 1 serving available
    menu_routes.update_menu_recipe(
        matcha_latte.id,
        MenuRecipeUpdate(
            items=[
                RecipeItemInput(inventory_id=matcha.id, quantity_required=0.03),
                RecipeItemInput(inventory_id=milk.id, quantity_required=0.25),
            ]
        ),
        db=db,
        current_user=manager,
    )

    # 6. Product with sufficient stock
    latte_res = menu_routes.read_menu(latte.id, db=db)
    assert latte_res.availability_status == "available"
    assert latte_res.stock_status == "in_stock"
    assert latte_res.is_available is True
    assert latte_res.available_quantity is None
    assert latte_res.recipe_items == []

    # Default display setting is show_badge
    default_setting = settings_routes.read_availability_settings(db=db, current_user=cashier)
    assert default_setting["out_of_stock_display"] == "show_badge"

    # 7. Deduct milk down to 0.5 L -> reaches min_stock_level (Low Stock, still orderable!)
    inventory_routes.update_stock_level(
        milk.id,
        InventoryStockUpdate(amount=0.5, action="deduct"),
        db=db,
        current_user=manager,
    )
    latte_low = menu_routes.read_menu(latte.id, db=db)
    assert latte_low.availability_status == "low_stock"
    assert latte_low.stock_status == "low_stock"
    assert latte_low.is_available is True
    assert latte_low.available_quantity is None
    assert latte_low.low_stock_ingredients == []

    # Checkout 1 Latte -> deducts 0.05 beans & 0.25 milk (leaving 0.25 milk = 1 Latte left!)
    order1 = order_routes.create_order(
        OrderCreate(items=[OrderItemCreate(menu_id=latte.id, quantity=1)]),
        db=db,
        current_user=cashier,
    )
    payment_routes.checkout_order(
        PaymentCreate(order_id=order1.id, amount_received=5.0, payment_currency="USD"),
        db=db,
        current_user=cashier,
    )

    # Idempotency: calling deduct_inventory_for_order again must NOT deduct twice
    deduct_inventory_for_order(db, order_routes.crud_order.get_order(db, order1.id), performed_by="Retry")
    milk_orm = inventory_routes.crud_inventory.get_inventory_item(db, milk.id)
    beans_orm = inventory_routes.crud_inventory.get_inventory_item(db, beans.id)
    assert round(milk_orm.quantity, 4) == 0.25
    assert round(beans_orm.quantity, 4) == 0.95

    # Checkout 1 Matcha Latte -> uses remaining 0.25 L milk -> milk reaches 0.0 L!
    order2 = order_routes.create_order(
        OrderCreate(items=[OrderItemCreate(menu_id=matcha_latte.id, quantity=1)]),
        db=db,
        current_user=cashier,
    )
    payment_routes.checkout_order(
        PaymentCreate(order_id=order2.id, amount_received=5.0, payment_currency="USD"),
        db=db,
        current_user=cashier,
    )

    # 8. Both Latte and Matcha Latte are now Out of Stock
    latte_oos = menu_routes.read_menu(latte.id, db=db)
    assert latte_oos.availability_status == "out_of_stock"
    assert latte_oos.stock_status == "out_of_stock"
    assert latte_oos.is_available is False
    assert latte_oos.available_quantity is None
    assert latte_oos.out_of_stock_ingredients == []

    # 12. Attempt to order an unavailable / out-of-stock product is blocked
    with pytest.raises(HTTPException) as oos_err:
        order_routes.create_order(
            OrderCreate(items=[OrderItemCreate(menu_id=latte.id, quantity=1)]),
            db=db,
            current_user=cashier,
        )
    assert oos_err.value.status_code == 409

    # 10. Show out-of-stock products with badges (pos_view still returns Latte with out_of_stock)
    pos_shown = menu_routes.read_menus(pos_view=True, db=db)
    assert {m.name for m in pos_shown} == {"Latte", "Matcha Latte"}

    # 9. Hide out-of-stock products in POS while keeping visible in Admin catalog
    settings_routes.update_availability_settings(
        AvailabilitySettingsUpdate(out_of_stock_display="hide"),
        db=db,
        current_user=_admin_user(),
    )
    pos_hidden = menu_routes.read_menus(pos_view=True, db=db)
    assert pos_hidden == []
    admin_catalog = menu_routes.read_menus(pos_view=False, db=db)
    assert len(admin_catalog) == 2

    # 11. Cancel order2 restores stock (0.25 L milk & 0.03 kg matcha), and cancelling twice does not restore twice!
    cancelled = order_routes.cancel_order(order2.id, db=db, current_user=manager)
    assert cancelled.status == "Cancelled"
    order_routes.cancel_order(order2.id, db=db, current_user=manager)
    milk_orm = inventory_routes.crud_inventory.get_inventory_item(db, milk.id)
    matcha_orm = inventory_routes.crud_inventory.get_inventory_item(db, matcha.id)
    assert round(milk_orm.quantity, 4) == 0.25
    assert round(matcha_orm.quantity, 4) == 0.05

    # Replenish milk to 2.0 L -> restores Latte & Matcha Latte availability and re-appears in POS even in hide mode!
    inventory_routes.update_stock_level(
        milk.id,
        InventoryStockUpdate(amount=1.75, action="add"),
        db=db,
        current_user=manager,
    )
    pos_restored = menu_routes.read_menus(pos_view=True, db=db)
    assert {m.name for m in pos_restored} == {"Latte", "Matcha Latte"}
    assert menu_routes.read_menu(latte.id, db=db).availability_status == "available"

    # Negative inventory prevention on manual stock deduction
    with pytest.raises(HTTPException) as neg_err:
        inventory_routes.update_stock_level(
            milk.id,
            InventoryStockUpdate(amount=100.0, action="deduct"),
            db=db,
            current_user=manager,
        )
    assert neg_err.value.status_code == 409

    # Ingredient usage summary on inventory response
    inv_list = inventory_routes.read_inventory_items(db=db, current_user=manager)
    milk_item = next(item for item in inv_list if item.id == milk.id)
    assert {u.menu_name for u in milk_item.used_in_products} == {"Latte", "Matcha Latte"}
    assert milk_item.total_deducted > 0


def test_combined_cart_ingredient_demand_prevents_over_ordering(stock_db):
    db = stock_db
    manager = _manager_user()
    cashier = _cashier_user()

    cat = category_routes.create_category(CategoryCreate(name="Hot Coffee"), db=db, current_user=manager)
    milk = inventory_routes.create_inventory_item(
        InventoryCreate(item_name="Oat Milk", category="Dairy", quantity=0.3, unit="L", min_stock_level=0.1),
        db=db,
        current_user=manager,
    )
    cappuccino = menu.Menu(code="CAP-1", category_id=cat.id, name="Oat Cappuccino", price=3.5, status=True)
    flat_white = menu.Menu(code="FW-1", category_id=cat.id, name="Oat Flat White", price=3.5, status=True)
    db.add_all([cappuccino, flat_white])
    db.commit()
    db.refresh(cappuccino)
    db.refresh(flat_white)

    menu_routes.update_menu_recipe(
        cappuccino.id,
        MenuRecipeUpdate(items=[RecipeItemInput(inventory_id=milk.id, quantity_required=0.2)]),
        db=db,
        current_user=manager,
    )
    menu_routes.update_menu_recipe(
        flat_white.id,
        MenuRecipeUpdate(items=[RecipeItemInput(inventory_id=milk.id, quantity_required=0.2)]),
        db=db,
        current_user=manager,
    )

    # Each drink individually has 1 serving available, but ordering both requires 0.4 L > 0.3 L!
    with pytest.raises(HTTPException) as err:
        order_routes.create_order(
            OrderCreate(
                items=[
                    OrderItemCreate(menu_id=cappuccino.id, quantity=1),
                    OrderItemCreate(menu_id=flat_white.id, quantity=1),
                ]
            ),
            db=db,
            current_user=cashier,
        )
    assert err.value.status_code == 409


def test_order_and_payment_retries_are_idempotent_and_deduct_stock_once(stock_db):
    db = stock_db
    manager = _manager_user()
    cashier = _cashier_user()
    category = category_routes.create_category(
        CategoryCreate(name="Coffee"),
        db=db,
        current_user=manager,
    )
    beans = inventory_routes.create_inventory_item(
        InventoryCreate(
            item_name="Coffee Beans",
            category="Coffee",
            quantity=0.5,
            unit="kg",
            min_stock_level=0.1,
        ),
        db=db,
        current_user=manager,
    )
    espresso = menu.Menu(
        code="ESP-IDEMPOTENT",
        category_id=category.id,
        name="Espresso",
        price=3.0,
        status=True,
    )
    db.add(espresso)
    db.commit()
    db.refresh(espresso)
    menu_routes.update_menu_recipe(
        espresso.id,
        MenuRecipeUpdate(items=[RecipeItemInput(inventory_id=beans.id, quantity_required=0.25)]),
        db=db,
        current_user=manager,
    )

    order_key = UUID("5d7cdb03-d583-4a2a-a5c2-9ecf06db4d19")
    order_request = OrderCreate(
        items=[OrderItemCreate(menu_id=espresso.id, quantity=1)],
        idempotency_key=order_key,
    )
    created_order = order_routes.create_order(
        order_request,
        db=db,
        current_user=cashier,
    )
    retried_order = order_routes.create_order(
        order_request,
        db=db,
        current_user=cashier,
    )
    assert retried_order.id == created_order.id
    assert db.query(order.Order).filter(order.Order.uuid == str(order_key)).count() == 1

    payment_key = UUID("15c494c3-6800-4c50-9371-4fbc52ccf589")
    payment_request = PaymentCreate(
        order_id=created_order.id,
        amount_received=3.0,
        payment_currency="USD",
        idempotency_key=payment_key,
    )
    first_payment = payment_routes.checkout_order(
        payment_request,
        db=db,
        current_user=cashier,
    )
    retried_payment = payment_routes.checkout_order(
        payment_request,
        db=db,
        current_user=cashier,
    )
    assert retried_payment.id == first_payment.id
    assert db.query(payment.Payment).filter(payment.Payment.uuid == str(payment_key)).count() == 1
    assert inventory_routes.crud_inventory.get_inventory_item(db, beans.id).quantity == 0.25
