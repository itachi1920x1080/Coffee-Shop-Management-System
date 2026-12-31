from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.crud.crud_discount import create_discount, get_discount_history
from app.crud.crud_menu import create_menu, update_menu
from app.crud.crud_order import create_order, preview_order
from app.db.database import Base
from app.models import booking, category, customer, discount, discount_history, expense, inventory, menu, order, payment, poster, recommendation_log, table, user, user_activity, workspace
from app.schemas.discount import DiscountCreate, NewDrinkDiscountCreate
from app.schemas.menu import MenuCreate, MenuUpdate
from app.schemas.order import OrderCreate, OrderItemCreate


@pytest.fixture
def promotion_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        coffee = category.Category(name="Coffee")
        tea = category.Category(name="Tea")
        db.add_all([coffee, tea])
        db.flush()
        latte = menu.Menu(
            code="LATTE-PROMO",
            category_id=coffee.id,
            name="Latte",
            price=5.0,
        )
        cappuccino = menu.Menu(
            code="CAPPUCCINO-PROMO",
            category_id=coffee.id,
            name="Cappuccino",
            price=3.0,
        )
        matcha = menu.Menu(
            code="MATCHA-PROMO",
            category_id=tea.id,
            name="Matcha",
            price=4.0,
        )
        db.add_all([latte, cappuccino, matcha])
        db.commit()
        yield db, coffee, tea, latte, cappuccino, matcha
    engine.dispose()


def make_promotion(**overrides):
    values = {
        "name": "Category promotion",
        "discount_value": 20,
        "discount_unit": "percentage",
        "start_date": date.today() - timedelta(days=1),
        "end_date": date.today() + timedelta(days=1),
        "is_active": True,
        "target_type": "all_products",
    }
    values.update(overrides)
    return DiscountCreate(**values)


def test_single_and_multiple_category_promotions_target_only_selected_categories(promotion_db):
    db, coffee, tea, latte, _, matcha = promotion_db
    single = create_discount(
        db,
        make_promotion(
            name="Coffee only",
            target_type="categories",
            category_ids=[coffee.id],
        ),
    )
    assert single.category_ids == [coffee.id]
    history = get_discount_history(db, discount_id=single.id)
    assert len(history) == 1
    assert history[0].event == "applied"

    coffee_order = create_order(
        db,
        OrderCreate(items=[OrderItemCreate(menu_id=latte.id, quantity=1)]),
    )
    assert coffee_order.total_amount == 4.0

    create_discount(
        db,
        make_promotion(
            name="Coffee and tea",
            target_type="categories",
            category_ids=[coffee.id, tea.id],
            discount_value=25,
        ),
    )
    mixed_order = create_order(
        db,
        OrderCreate(
            items=[
                OrderItemCreate(menu_id=latte.id, quantity=1),
                OrderItemCreate(menu_id=matcha.id, quantity=1),
            ]
        ),
    )
    assert mixed_order.total_amount == 6.75


def test_specific_products_only_receive_the_product_promotion(promotion_db):
    db, _, _, latte, _, matcha = promotion_db
    create_discount(
        db,
        make_promotion(
            target_type="products",
            menu_ids=[latte.id],
            discount_value=50,
        ),
    )
    result = preview_order(
        db,
        OrderCreate(
            items=[
                OrderItemCreate(menu_id=latte.id, quantity=1),
                OrderItemCreate(menu_id=matcha.id, quantity=1),
            ]
        ),
    )
    assert result["item_discount_amount"] == 2.5
    assert result["total_amount"] == 6.5


def test_introductory_product_discount_saves_target_relationship(promotion_db):
    db, coffee, _, _, _, _ = promotion_db
    created = create_menu(
        db,
        MenuCreate(
            code="NEW-DRINK-PROMO",
            category_id=coffee.id,
            name="Honey Cinnamon Latte",
            price=5.5,
            introductory_discount=NewDrinkDiscountCreate(
                name="New drink launch",
                discount_value=10,
                discount_unit="percentage",
                start_date=date.today() - timedelta(days=1),
                end_date=date.today() + timedelta(days=7),
            ),
        ),
    )

    saved_discount = db.query(discount.Discount).one()
    assert created.id == saved_discount.menu_ids[0]
    assert saved_discount.discount_type == "individual"


def test_fixed_category_discount_is_checked_when_products_are_added_or_reassigned(promotion_db):
    db, _, _, _, _, matcha = promotion_db
    bakery = category.Category(name="Bakery")
    db.add(bakery)
    db.flush()
    create_discount(
        db,
        make_promotion(
            target_type="categories",
            category_ids=[bakery.id],
            discount_value=4.5,
            discount_unit="fixed",
        ),
    )

    with pytest.raises(ValueError, match="cannot exceed"):
        create_menu(
            db,
            MenuCreate(
                code="LOW-PRICE-COFFEE",
                category_id=bakery.id,
                name="Small Drip Coffee",
                price=3.5,
            ),
        )
    with pytest.raises(ValueError, match="cannot exceed"):
        update_menu(db, matcha, MenuUpdate(category_id=bakery.id))


def test_buy_x_get_y_gives_free_items_from_the_cheapest_eligible_products(promotion_db):
    db, coffee, _, latte, cappuccino, matcha = promotion_db
    create_discount(
        db,
        make_promotion(
            name="Buy one coffee, get one free",
            target_type="buy_x_get_y",
            scope_type="categories",
            category_ids=[coffee.id],
            buy_quantity=1,
            get_quantity=1,
        ),
    )
    result = preview_order(
        db,
        OrderCreate(
            items=[
                OrderItemCreate(menu_id=latte.id, quantity=1),
                OrderItemCreate(menu_id=cappuccino.id, quantity=1),
                OrderItemCreate(menu_id=matcha.id, quantity=1),
            ]
        ),
    )
    assert result["item_discount_amount"] == 3.0
    assert result["total_amount"] == 9.0
    assert next(line for line in result["items"] if line["menu_id"] == cappuccino.id)["discount_amount"] == 3.0
    assert next(line for line in result["items"] if line["menu_id"] == matcha.id)["discount_amount"] == 0.0


def test_overlap_uses_best_savings_then_more_specific_target(promotion_db):
    db, coffee, _, latte, _, _ = promotion_db
    create_discount(db, make_promotion(name="All products", discount_value=20))
    create_discount(
        db,
        make_promotion(
            name="Coffee category",
            target_type="categories",
            category_ids=[coffee.id],
            discount_value=20,
        ),
    )
    result = preview_order(
        db,
        OrderCreate(items=[OrderItemCreate(menu_id=latte.id, quantity=1)]),
    )
    assert result["items"][0]["discount_name"] == "Coffee category"
    assert result["total_amount"] == 4.0


def test_expiration_code_requirement_and_purchase_caps(promotion_db):
    db, _, _, latte, _, _ = promotion_db
    create_discount(
        db,
        make_promotion(
            name="Expired",
            start_date=date.today() - timedelta(days=3),
            end_date=date.today() - timedelta(days=1),
        ),
    )
    expired_result = preview_order(
        db,
        OrderCreate(items=[OrderItemCreate(menu_id=latte.id, quantity=1)]),
    )
    assert expired_result["total_amount"] == 5.0

    create_discount(
        db,
        make_promotion(
            name="Capped code",
            discount_value=50,
            discount_code="coffee50",
            minimum_purchase=10,
            maximum_discount=2,
        ),
    )
    items = [OrderItemCreate(menu_id=latte.id, quantity=2)]
    assert preview_order(db, OrderCreate(items=items))["total_amount"] == 10.0
    code_result = preview_order(
        db,
        OrderCreate(items=items, promotion_code="COFFEE50"),
    )
    assert code_result["item_discount_amount"] == 2.0
    assert code_result["total_amount"] == 8.0
    with pytest.raises(ValueError, match="does not apply"):
        preview_order(
            db,
            OrderCreate(
                items=[OrderItemCreate(menu_id=latte.id, quantity=1)],
                promotion_code="COFFEE50",
            ),
        )
