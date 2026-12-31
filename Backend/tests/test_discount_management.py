from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.deps import get_current_manager
from app.crud.crud_discount import (
    create_discount,
    get_discount_history,
    set_discount_active,
)
from app.crud.crud_menu import create_menu
from app.crud.crud_order import create_order
from app.db.database import Base
from app.models import booking, category, customer, discount, expense, inventory, menu, order, payment, poster, recommendation_log, table, user, workspace
from app.schemas.discount import DiscountCreate
from app.schemas.menu import MenuCreate
from app.schemas.order import OrderCreate, OrderItemCreate


@pytest.fixture
def discount_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        test_category = category.Category(name="Coffee")
        db.add(test_category)
        db.flush()
        test_menu = menu.Menu(
            code="LATTE-01",
            category_id=test_category.id,
            name="Latte",
            price=5.0,
        )
        db.add(test_menu)
        db.commit()
        yield db, test_category, test_menu
    engine.dispose()


def discount_input(**overrides):
    values = {
        "name": "Coffee special",
        "discount_type": "all_menu",
        "menu_id": None,
        "discount_value": 20,
        "discount_unit": "percentage",
        "start_date": date.today() - timedelta(days=1),
        "end_date": date.today() + timedelta(days=1),
        "is_active": True,
        "description": None,
    }
    values.update(overrides)
    return DiscountCreate(**values)


def test_manager_is_authorized_but_cashier_cannot_manage_discounts():
    manager = SimpleNamespace(role="manager")
    cashier = SimpleNamespace(role="cashier")

    assert get_current_manager(manager) is manager
    with pytest.raises(HTTPException) as error:
        get_current_manager(cashier)
    assert error.value.status_code == 403


def test_all_menu_fixed_discount_cannot_exceed_a_drink_price(discount_db):
    db, _, _ = discount_db

    with pytest.raises(ValueError, match="Discount cannot exceed the original drink price"):
        create_discount(
            db,
            discount_input(discount_value=5.01, discount_unit="fixed"),
        )


def test_active_discount_is_used_and_snapshotted_at_checkout(discount_db):
    db, _, latte = discount_db
    create_discount(db, discount_input())

    result = create_order(
        db,
        OrderCreate(items=[OrderItemCreate(menu_id=latte.id, quantity=1)]),
    )

    assert result.subtotal_amount == 5.0
    assert result.items[0].discount_amount == 1.0
    assert result.items[0].discount_name == "Coffee special"
    assert result.items[0].discount_type == "all_menu"
    assert result.items[0].discount_value == 20
    assert result.items[0].discount_unit == "percentage"
    assert result.items[0].discounted_subtotal == 4.0
    assert result.total_amount == 4.0


def test_duplicate_product_lines_are_consolidated_and_discounted_once(discount_db):
    db, _, latte = discount_db
    create_discount(
        db,
        discount_input(
            discount_type="individual",
            menu_id=latte.id,
            discount_value=0.5,
            discount_unit="fixed",
        ),
    )

    result = create_order(
        db,
        OrderCreate(
            items=[
                OrderItemCreate(menu_id=latte.id, quantity=1),
                OrderItemCreate(menu_id=latte.id, quantity=2),
            ]
        ),
    )

    assert len(result.items) == 1
    assert result.items[0].quantity == 3
    assert result.items[0].subtotal == 15.0
    assert result.items[0].discount_amount == 1.5
    assert result.items[0].discounted_subtotal == 13.5
    assert result.total_amount == 13.5


def test_expired_product_discount_is_not_applied(discount_db):
    db, _, latte = discount_db
    create_discount(
        db,
        discount_input(
            discount_type="individual",
            menu_id=latte.id,
            start_date=date.today() - timedelta(days=3),
            end_date=date.today() - timedelta(days=1),
        ),
    )

    result = create_order(
        db,
        OrderCreate(items=[OrderItemCreate(menu_id=latte.id, quantity=1)]),
    )

    assert result.items[0].discount_amount == 0
    assert result.items[0].discount_name is None
    assert result.total_amount == 5.0


def test_discount_history_preserves_applied_and_removed_actions(discount_db):
    db, _, latte = discount_db
    discount = create_discount(
        db,
        discount_input(
            discount_type="individual",
            menu_id=latte.id,
        ),
    )

    set_discount_active(db, discount, False)
    history = get_discount_history(db, menu_id=latte.id)

    assert [entry.event for entry in history] == ["deactivated", "applied"]
    assert all(entry.menu_name == "Latte" for entry in history)
    assert history[0].is_active is False


def test_new_drink_cannot_be_cheaper_than_an_active_fixed_all_menu_discount(discount_db):
    db, coffee_category, _ = discount_db
    create_discount(
        db,
        discount_input(discount_value=4, discount_unit="fixed"),
    )

    with pytest.raises(ValueError, match="Discount cannot exceed the original drink price"):
        create_menu(
            db,
            MenuCreate(
                code="ESPRESSO-01",
                name="Espresso",
                price=3.5,
                category_id=coffee_category.id,
            ),
        )
