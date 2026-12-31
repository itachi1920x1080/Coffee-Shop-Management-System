import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.crud.crud_order import create_order, recalculate_total
from app.crud.crud_payment import process_payment
from app.db.database import Base
from app.models import booking, category, customer, expense, inventory, menu, order, payment, poster, table, user
from app.models import recommendation_log
from app.schemas.order import OrderCreate, OrderItemCreate
from app.schemas.payment import PaymentCreate


@pytest.fixture
def order_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    test_session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = test_session()

    test_category = category.Category(name="Test Coffee")
    db.add(test_category)
    db.flush()
    test_menu = menu.Menu(
        code="TEST-COFFEE",
        category_id=test_category.id,
        name="Test Coffee",
        price=200.0,
    )
    db.add(test_menu)
    db.commit()

    try:
        yield db, test_menu
    finally:
        db.close()
        engine.dispose()


def make_order(db, menu_item, price, promotion_code=None):
    menu_item.price = price
    db.commit()
    return create_order(
        db,
        OrderCreate(
            items=[OrderItemCreate(menu_id=menu_item.id, quantity=1)],
            promotion_code=promotion_code,
        ),
    )


def test_action_color_applies_exactly_once_and_payment_uses_discounted_total(order_db):
    db, menu_item = order_db
    db_order = make_order(db, menu_item, 200.0, "ACTION_COLOR")

    assert db_order.subtotal_amount == 200.0
    assert db_order.discount_amount == 50.0
    assert db_order.total_amount == 150.0
    assert db_order.promotion_code == "ACTION_COLOR"

    recalculate_total(db, db_order.id)
    recalculate_total(db, db_order.id)
    assert db_order.discount_amount == 50.0
    assert db_order.total_amount == 150.0

    payment_record = process_payment(
        db,
        PaymentCreate(order_id=db_order.id, amount_received=150.0, payment_currency="USD"),
    )
    assert payment_record.order_id == db_order.id


def test_action_color_caps_discount_at_subtotal(order_db):
    db, menu_item = order_db
    db_order = make_order(db, menu_item, 20.0, "ACTION_COLOR")

    assert db_order.subtotal_amount == 20.0
    assert db_order.discount_amount == 20.0
    assert db_order.total_amount == 0.0


def test_order_without_action_color_keeps_existing_total_and_payment_flow(order_db):
    db, menu_item = order_db
    db_order = make_order(db, menu_item, 200.0)

    assert db_order.subtotal_amount == 200.0
    assert db_order.discount_amount == 0.0
    assert db_order.total_amount == 200.0

    payment_record = process_payment(
        db,
        PaymentCreate(order_id=db_order.id, amount_received=200.0, payment_currency="USD"),
    )
    assert payment_record.order_id == db_order.id
