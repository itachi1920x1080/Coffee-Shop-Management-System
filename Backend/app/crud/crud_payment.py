from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, selectinload

from app.models.order import Order
from app.models.payment import Payment
from app.schemas.payment import PaymentCreate
from app.services.inventory_service import deduct_inventory_for_order
from app.services.sync_service import queue_sync_change, trigger_background_sync_if_local

EXCHANGE_RATE = 4100.0


def process_payment(
    db: Session,
    payment_in: PaymentCreate,
    performed_by: str = "System",
):
    idempotency_key = str(payment_in.idempotency_key) if payment_in.idempotency_key else None
    if idempotency_key:
        existing_payment = db.query(Payment).filter(Payment.uuid == idempotency_key).first()
        if existing_payment:
            if existing_payment.order_id != payment_in.order_id:
                raise HTTPException(status_code=409, detail="Idempotency key was already used for another payment.")
            return existing_payment

    order = (
        db.query(Order)
        .options(selectinload(Order.items))
        .filter(Order.id == payment_in.order_id)
        .first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    existing_payment = db.query(Payment).filter(Payment.order_id == order.id).first()
    if existing_payment and idempotency_key == existing_payment.uuid:
        return existing_payment
    if order.status == "Cancelled":
        raise HTTPException(status_code=400, detail="Cannot pay a cancelled order")
    if order.status == "Paid":
        raise HTTPException(status_code=400, detail="This order is already paid")

    total_usd = float(order.total_amount or 0.0)
    total_khr = total_usd * EXCHANGE_RATE

    change_usd = 0.0
    change_khr = 0.0

    if payment_in.payment_currency == "USD":
        if payment_in.amount_received < total_usd:
            raise HTTPException(status_code=400, detail="Not enough money provided (USD)")
        change_usd = payment_in.amount_received - total_usd
        change_khr = change_usd * EXCHANGE_RATE
    elif payment_in.payment_currency == "KHR":
        if payment_in.amount_received < total_khr:
            raise HTTPException(status_code=400, detail="Not enough money provided (KHR)")
        change_khr = payment_in.amount_received - total_khr
        change_usd = change_khr / EXCHANGE_RATE

    try:
        deductions, inv_logs = deduct_inventory_for_order(
            db,
            order,
            performed_by=performed_by,
        )
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(error)) from error
    except OperationalError as error:
        db.rollback()
        if db.get_bind().dialect.name == "sqlite" and any(
            lock_error in str(error).casefold()
            for lock_error in ("database is locked", "database is busy", "busy_snapshot")
        ):
            raise HTTPException(
                status_code=409,
                detail="Inventory changed during checkout. Please retry the payment.",
            ) from error
        raise

    payment_data = {
        "order_id": order.id,
        "exchange_rate": EXCHANGE_RATE,
        "amount_received": payment_in.amount_received,
        "payment_currency": payment_in.payment_currency,
        "change_usd": round(change_usd, 2),
        "change_khr": round(change_khr, 0),
    }
    if idempotency_key:
        payment_data["uuid"] = idempotency_key
    db_payment = Payment(**payment_data)
    db.add(db_payment)

    now = datetime.now(timezone.utc)
    order.status = "Paid"
    order.updated_at = now

    if order.booking_id and order.booking:
        order.booking.payment_status = "Paid"
        order.booking.payment_note = "Paid together with coffee order"
        order.booking.updated_at = now
        db.add(order.booking)
        db.flush()
        queue_sync_change(db, "booking", order.booking, operation="upsert")

    db.add(order)
    db.flush()

    for deduction in deductions:
        queue_sync_change(db, "order_inventory_deduction", deduction, operation="upsert")
    for log_entry in inv_logs:
        queue_sync_change(db, "inventory_log", log_entry, operation="stock_delta")
    queue_sync_change(db, "order", order, operation="upsert")
    queue_sync_change(db, "payment", db_payment, operation="upsert")

    db.commit()
    db.refresh(db_payment)
    trigger_background_sync_if_local(db)
    return db_payment
