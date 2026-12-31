from datetime import datetime, time, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.crud.crud_dashboard import get_dashboard_metrics
from app.db.database import Base
from app.models import Customer, Expense, Order


def test_dashboard_metrics_include_paid_orders_and_expenses_for_utc_today():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    today = datetime.now(timezone.utc).date()
    start_of_today = datetime.combine(today, time.min)
    yesterday = start_of_today - timedelta(seconds=1)

    try:
        with Session(engine) as db:
            db.add_all(
                [
                    Customer(name="Today Customer", phone="555-0001"),
                    Order(
                        order_number="TODAY-PAID",
                        status="Paid",
                        total_amount=24.5,
                        created_at=start_of_today + timedelta(hours=12),
                    ),
                    Order(
                        order_number="YESTERDAY-PAID",
                        status="Paid",
                        total_amount=100,
                        created_at=yesterday,
                    ),
                    Order(
                        order_number="TODAY-PENDING",
                        status="Pending",
                        total_amount=80,
                        created_at=start_of_today + timedelta(hours=13),
                    ),
                    Expense(
                        title="Today's supplies",
                        amount=4.5,
                        category="Supplies",
                        created_at=start_of_today + timedelta(hours=14),
                    ),
                    Expense(
                        title="Yesterday's supplies",
                        amount=50,
                        category="Supplies",
                        created_at=yesterday,
                    ),
                ]
            )
            db.commit()

            metrics = get_dashboard_metrics(db)

        assert metrics.today_orders_count == 1
        assert metrics.today_income == 24.5
        assert metrics.total_expenses == 4.5
        assert metrics.net_profit == 20
        assert metrics.total_customers == 1
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()
