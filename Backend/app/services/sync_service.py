from datetime import date, datetime, timezone
import hashlib
import json
import logging
import threading
import time
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.db.database import (
    CloudSessionLocal,
    LocalSessionLocal,
    check_cloud_connectivity,
    cloud_engine,
    local_engine,
)
from app.db.schema_sync import ensure_cloud_schema, ensure_local_schema
from app.models.booking import Booking, Room
from app.models.category import Category
from app.models.customer import Customer
from app.models.discount import Discount
from app.models.expense import Expense
from app.models.inventory import Inventory, InventoryLog
from app.models.menu import Menu
from app.models.order import Order, OrderItem
from app.models.payment import Payment
from app.models.stock_control import MenuRecipeItem, OrderInventoryDeduction, SystemSetting
from app.models.sync import SyncConflict, SyncOutbox, SyncState, SyncTombstone
from app.models.table import Table
from app.models.user import User
from app.models.workspace import Building, Floor, SofaArea

logger = logging.getLogger(__name__)

ENTITY_PRIORITY = {
    "user": 1,
    "building": 2,
    "floor": 3,
    "category": 4,
    "inventory": 5,
    "menu": 6,
    "menu_recipe": 7,
    "customer": 8,
    "table": 9,
    "room": 10,
    "sofa_area": 11,
    "booking": 12,
    "discount": 13,
    "order": 14,
    "order_item": 15,
    "order_inventory_deduction": 16,
    "payment": 17,
    "inventory_log": 18,
    "expense": 19,
    "setting": 20,
}

SYNC_STATE_KEY = "primary"
_sync_lock = threading.Lock()
_cloud_schema_initialized = False
_stop_event = threading.Event()
_worker_thread: threading.Thread | None = None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_value(value: Any) -> Any:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, list):
        return [_normalize_value(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _normalize_value(v) for k, v in sorted(value.items())}
    return value


def _serialize_entity(entity_type: str, obj: Any) -> dict[str, Any]:
    if entity_type != "setting" and not getattr(obj, "uuid", None):
        raise ValueError(
            f"Cannot synchronize existing {entity_type} record without a UUID."
        )
    if entity_type == "user":
        return {
            "uuid": obj.uuid,
            "username": obj.username,
            "email": obj.email,
            "hashed_password": obj.hashed_password,
            "is_active": bool(obj.is_active),
            "role": obj.role,
            "full_name": obj.full_name,
            "phone": obj.phone,
            "profile_image": obj.profile_image,
            "joined_at": _normalize_value(obj.joined_at),
            "last_login": _normalize_value(obj.last_login),
            "notification_preferences": _normalize_value(obj.notification_preferences or {}),
            "token_version": int(obj.token_version or 0),
        }
    if entity_type == "building":
        return {"uuid": obj.uuid, "name": obj.name}
    if entity_type == "floor":
        return {
            "uuid": obj.uuid,
            "building_uuid": obj.building.uuid if obj.building else None,
            "number": int(obj.number),
            "name": obj.name,
        }
    if entity_type == "category":
        return {
            "uuid": obj.uuid,
            "name": obj.name,
            "description": obj.description,
            "icon": obj.icon,
            "status": obj.status or "Active",
        }
    if entity_type == "inventory":
        return {
            "uuid": obj.uuid,
            "item_name": obj.item_name,
            "category": obj.category,
            "quantity": _normalize_value(float(obj.quantity or 0.0)),
            "unit": obj.unit,
            "min_stock_level": _normalize_value(float(obj.min_stock_level or 0.0)),
            "last_updated": _normalize_value(obj.last_updated),
        }
    if entity_type == "menu":
        return {
            "uuid": obj.uuid,
            "code": obj.code,
            "category_uuid": obj.category.uuid if obj.category else None,
            "name": obj.name,
            "price": _normalize_value(float(obj.price)),
            "description": obj.description,
            "image": obj.image,
            "status": bool(obj.status),
        }
    if entity_type == "menu_recipe":
        return {
            "uuid": obj.uuid,
            "menu_uuid": obj.menu.uuid if obj.menu else None,
            "inventory_uuid": obj.inventory.uuid if obj.inventory else None,
            "quantity_required": _normalize_value(float(obj.quantity_required)),
        }
    if entity_type == "customer":
        return {
            "uuid": obj.uuid,
            "name": obj.name,
            "phone": obj.phone,
            "email": obj.email,
            "is_regular": bool(obj.is_regular),
            "visit_count": int(obj.visit_count or 0),
        }
    if entity_type == "table":
        return {
            "uuid": obj.uuid,
            "number": obj.number,
            "capacity": int(obj.capacity),
            "status": obj.status or "Available",
            "floor": obj.floor or "Ground Floor",
        }
    if entity_type == "room":
        return {
            "uuid": obj.uuid,
            "name": obj.name,
            "capacity": int(obj.capacity or 1),
            "price_per_hour": _normalize_value(float(obj.price_per_hour or 0.0)),
            "status": obj.status or "Available",
            "floor": obj.floor,
        }
    if entity_type == "sofa_area":
        return {
            "uuid": obj.uuid,
            "name": obj.name,
            "floor": obj.floor,
            "capacity": int(obj.capacity or 4),
            "status": obj.status or "Available",
        }
    if entity_type == "booking":
        return {
            "uuid": obj.uuid,
            "room_uuid": obj.room.uuid if obj.room else None,
            "customer_name": obj.customer_name,
            "customer_phone": obj.customer_phone,
            "start_time": _normalize_value(obj.start_time),
            "end_time": _normalize_value(obj.end_time),
            "status": obj.status,
            "payment_status": obj.payment_status,
            "payment_note": obj.payment_note,
            "total_price": _normalize_value(float(obj.total_price or 0.0)),
            "created_at": _normalize_value(obj.created_at),
        }
    if entity_type == "discount":
        return {
            "uuid": obj.uuid,
            "name": obj.name,
            "discount_type": obj.discount_type,
            "menu_uuid": obj.menu.uuid if obj.menu else None,
            "target_type": obj.target_type,
            "scope_type": obj.scope_type,
            "discount_code": obj.discount_code,
            "discount_value": _normalize_value(float(obj.discount_value)),
            "discount_unit": obj.discount_unit,
            "minimum_purchase": _normalize_value(obj.minimum_purchase) if obj.minimum_purchase is not None else None,
            "maximum_discount": _normalize_value(obj.maximum_discount) if obj.maximum_discount is not None else None,
            "buy_quantity": obj.buy_quantity,
            "get_quantity": obj.get_quantity,
            "start_date": _normalize_value(obj.start_date),
            "end_date": _normalize_value(obj.end_date),
            "is_active": bool(obj.is_active),
            "description": obj.description,
            "category_uuids": sorted(c.uuid for c in (obj.category_targets or []) if c.uuid),
            "menu_uuids": sorted(m.uuid for m in (obj.product_targets or []) if m.uuid),
        }
    if entity_type == "order":
        return {
            "uuid": obj.uuid,
            "order_number": obj.order_number,
            "table_uuid": obj.table.uuid if obj.table else None,
            "customer_uuid": obj.customer.uuid if obj.customer else None,
            "booking_uuid": obj.booking.uuid if obj.booking else None,
            "subtotal_amount": _normalize_value(float(obj.subtotal_amount or 0.0)),
            "discount_amount": _normalize_value(float(obj.discount_amount or 0.0)),
            "promotion_code": obj.promotion_code,
            "total_amount": _normalize_value(float(obj.total_amount or 0.0)),
            "status": obj.status,
            "created_at": _normalize_value(obj.created_at),
        }
    if entity_type == "order_item":
        return {
            "uuid": obj.uuid,
            "order_uuid": obj.order.uuid if obj.order else None,
            "menu_uuid": obj.menu.uuid if obj.menu else None,
            "quantity": int(obj.quantity),
            "subtotal": _normalize_value(float(obj.subtotal)),
            "discount_amount": _normalize_value(float(obj.discount_amount or 0.0)),
            "discount_name": obj.discount_name,
            "discount_type": obj.discount_type,
            "discount_value": _normalize_value(obj.discount_value) if obj.discount_value is not None else None,
            "discount_unit": obj.discount_unit,
        }
    if entity_type == "order_inventory_deduction":
        return {
            "uuid": obj.uuid,
            "order_uuid": obj.order.uuid if obj.order else None,
            "inventory_uuid": obj.inventory.uuid if obj.inventory else None,
            "quantity_deducted": _normalize_value(float(obj.quantity_deducted)),
            "restored": bool(obj.restored),
            "created_at": _normalize_value(obj.created_at),
            "restored_at": _normalize_value(obj.restored_at),
        }
    if entity_type == "payment":
        return {
            "uuid": obj.uuid,
            "order_uuid": obj.order.uuid if obj.order else None,
            "exchange_rate": _normalize_value(float(obj.exchange_rate)),
            "amount_received": _normalize_value(float(obj.amount_received)),
            "payment_currency": obj.payment_currency,
            "change_usd": _normalize_value(float(obj.change_usd)),
            "change_khr": _normalize_value(float(obj.change_khr)),
            "created_at": _normalize_value(obj.created_at),
        }
    if entity_type == "inventory_log":
        return {
            "uuid": obj.uuid,
            "inventory_uuid": obj.inventory.uuid if obj.inventory else None,
            "action": obj.action,
            "amount": _normalize_value(float(obj.amount)),
            "previous_quantity": _normalize_value(float(obj.previous_quantity)),
            "new_quantity": _normalize_value(float(obj.new_quantity)),
            "performed_by": obj.performed_by,
            "created_at": _normalize_value(obj.created_at),
        }
    if entity_type == "expense":
        return {
            "uuid": obj.uuid,
            "title": obj.title,
            "amount": _normalize_value(float(obj.amount)),
            "category": obj.category,
            "description": obj.description,
            "created_at": _normalize_value(obj.created_at),
        }
    if entity_type == "setting":
        return {
            "key": obj.key,
            "value": obj.value,
        }
    raise ValueError(f"Unsupported sync entity type: {entity_type}")


def compute_entity_hash(entity_type: str, obj: Any) -> str:
    data = _serialize_entity(entity_type, obj)
    # Exclude non-business volatile timestamps from conflict hashing where appropriate
    comparable = {
        k: v
        for k, v in data.items()
        if k not in {"last_login", "last_updated", "created_at"}
    }
    encoded = json.dumps(comparable, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _display_name_for(entity_type: str, data: dict[str, Any]) -> str:
    for key in ("name", "item_name", "order_number", "number", "title", "username", "key"):
        if data.get(key):
            return f"{entity_type}: {data[key]}"
    return f"{entity_type}: {data.get('uuid', 'unknown')}"


def _is_app_local_db(db: Session) -> bool:
    try:
        bind = db.get_bind()
        if bind is None:
            return False
        if bind is local_engine:
            return True
        return str(bind.url) == str(local_engine.url)
    except Exception:
        return False


def queue_sync_change(
    db: Session,
    entity_type: str,
    record: Any,
    operation: str = "upsert",
    payload_override: dict[str, Any] | None = None,
) -> SyncOutbox | None:
    """
    Record a transactional sync outbox event inside the active database transaction.
    Marks the record as `pending` until synchronized with NeonDB.
    """
    if not isinstance(db, Session):
        return None
    if settings.API_DATABASE_MODE == "postgres" and not _is_app_local_db(db):
        return None
    record_uuid = getattr(record, "uuid", None) or getattr(record, "key", None)
    if not record_uuid:
        raise ValueError(f"Cannot queue {entity_type} synchronization without a UUID or key.")

    now = _utcnow()
    if hasattr(record, "sync_status") and operation != "delete":
        record.sync_status = "pending"
    if hasattr(record, "updated_at") and operation != "delete":
        record.updated_at = now

    if payload_override is not None:
        payload = _normalize_value(payload_override)
    elif operation == "delete":
        payload = {"uuid": str(record_uuid)}
    else:
        payload = _serialize_entity(entity_type, record)

    local_id = str(getattr(record, "id", None) or getattr(record, "key", ""))

    # Coalesce pending upsert/delete events for the same record (never coalesce append-only logs)
    if entity_type not in {"inventory_log", "order_inventory_deduction"}:
        existing = (
            db.query(SyncOutbox)
            .filter(
                SyncOutbox.entity_type == entity_type,
                SyncOutbox.record_uuid == str(record_uuid),
                SyncOutbox.status.in_(["pending", "failed"]),
            )
            .order_by(SyncOutbox.id.desc())
            .first()
        )
        if existing is not None:
            existing.operation = operation
            existing.local_id = local_id
            existing.payload = payload
            existing.status = "pending"
            existing.last_error = None
            existing.updated_at = now
            db.add(existing)
            return existing

    entry = SyncOutbox(
        record_uuid=str(record_uuid),
        entity_type=entity_type,
        local_id=local_id,
        operation=operation,
        payload=payload,
        status="pending",
        retry_count=0,
        created_at=now,
        updated_at=now,
    )
    db.add(entry)
    return entry


def _get_or_create_sync_state(db: Session) -> SyncState:
    state = db.query(SyncState).filter(SyncState.key == SYNC_STATE_KEY).first()
    if state is None:
        state = SyncState(
            key=SYNC_STATE_KEY,
            status="OFFLINE",
            is_online=0,
            updated_at=_utcnow(),
        )
        db.add(state)
        db.flush()
    return state


def get_sync_status_summary(db: Session) -> dict[str, Any]:
    if settings.API_DATABASE_MODE == "postgres":
        db.execute(text("SELECT 1"))
        return {
            "status": "ONLINE",
            "is_online": True,
            "cloud_configured": True,
            "cloud_target": "PostgreSQL Primary",
            "local_storage": "PostgreSQL Primary",
            "last_successful_sync_at": None,
            "last_attempt_at": None,
            "last_error": None,
            "pending_count": 0,
            "synced_count": 0,
            "failed_count": 0,
            "conflict_count": 0,
        }

    state = _get_or_create_sync_state(db)
    pending_count = db.query(SyncOutbox).filter(SyncOutbox.status == "pending").count()
    synced_count = db.query(SyncOutbox).filter(SyncOutbox.status == "synced").count()
    failed_count = db.query(SyncOutbox).filter(SyncOutbox.status == "failed").count()
    conflict_count = db.query(SyncConflict).filter(SyncConflict.status == "open").count()

    effective_status = state.status
    if effective_status == "ONLINE" and (failed_count > 0 or conflict_count > 0):
        effective_status = "SYNC_ERROR"

    return {
        "status": effective_status,
        "is_online": bool(state.is_online),
        "cloud_configured": True,
        "cloud_target": "NeonDB Cloud",
        "local_storage": "SQLite Local",
        "last_successful_sync_at": state.last_successful_sync_at,
        "last_attempt_at": state.last_attempt_at,
        "last_error": state.last_error,
        "pending_count": pending_count,
        "synced_count": synced_count,
        "failed_count": failed_count,
        "conflict_count": conflict_count,
    }


def refresh_connectivity_state(db: Session | None = None) -> tuple[bool, str | None]:
    if settings.API_DATABASE_MODE == "postgres":
        return check_cloud_connectivity()

    reachable, err = check_cloud_connectivity()
    own_session = db is None
    session = LocalSessionLocal() if own_session else db
    try:
        state = _get_or_create_sync_state(session)
        now = _utcnow()
        state.is_online = 1 if reachable else 0
        state.last_attempt_at = now
        if not reachable:
            state.status = "OFFLINE"
            state.last_error = "Cloud database unreachable. Operating in Offline Mode."
        else:
            failed_count = session.query(SyncOutbox).filter(SyncOutbox.status == "failed").count()
            conflict_count = session.query(SyncConflict).filter(SyncConflict.status == "open").count()
            if state.status != "SYNCING":
                state.status = "SYNC_ERROR" if (failed_count > 0 or conflict_count > 0) else "ONLINE"
            if failed_count == 0 and conflict_count == 0:
                state.last_error = None
        state.updated_at = now
        session.add(state)
        session.commit()
        return reachable, err
    finally:
        if own_session:
            session.close()


MODEL_MAP = {
    "user": User,
    "building": Building,
    "floor": Floor,
    "category": Category,
    "inventory": Inventory,
    "menu": Menu,
    "menu_recipe": MenuRecipeItem,
    "customer": Customer,
    "table": Table,
    "room": Room,
    "sofa_area": SofaArea,
    "booking": Booking,
    "discount": Discount,
    "order": Order,
    "order_item": OrderItem,
    "order_inventory_deduction": OrderInventoryDeduction,
    "payment": Payment,
    "inventory_log": InventoryLog,
    "expense": Expense,
    "setting": SystemSetting,
}

MUTABLE_CONFLICT_ENTITIES = {
    "user",
    "category",
    "inventory",
    "menu",
    "customer",
    "table",
    "room",
    "sofa_area",
    "booking",
    "discount",
    "expense",
    "setting",
}


def _find_by_uuid_or_natural_key(db: Session, entity_type: str, data: dict[str, Any]):
    model = MODEL_MAP[entity_type]
    if entity_type == "setting":
        setting_key = data.get("key") or data.get("uuid")
        if setting_key is None:
            return None
        return db.query(SystemSetting).filter(SystemSetting.key == setting_key).first()
    if data.get("uuid"):
        found = db.query(model).filter(model.uuid == data["uuid"]).first()
        if found is not None:
            return found
        if set(data).issubset({"uuid", "_deleted", "deleted_at"}):
            return None

    if entity_type == "user":
        return (
            db.query(User)
            .filter((User.username == data["username"]) | (User.email == data["email"]))
            .first()
        )
    if entity_type == "building":
        return db.query(Building).filter(Building.name == data["name"]).first()
    if entity_type == "floor":
        building = db.query(Building).filter(Building.uuid == data.get("building_uuid")).first()
        if building:
            return (
                db.query(Floor)
                .filter(Floor.building_id == building.id, Floor.number == data["number"])
                .first()
            )
    if entity_type == "category":
        return db.query(Category).filter(Category.name == data["name"]).first()
    if entity_type == "menu":
        return db.query(Menu).filter(Menu.code == data["code"]).first()
    if entity_type == "menu_recipe":
        menu = db.query(Menu).filter(Menu.uuid == data.get("menu_uuid")).first()
        inv = db.query(Inventory).filter(Inventory.uuid == data.get("inventory_uuid")).first()
        if menu and inv:
            return (
                db.query(MenuRecipeItem)
                .filter(MenuRecipeItem.menu_id == menu.id, MenuRecipeItem.inventory_id == inv.id)
                .first()
            )
    if entity_type == "customer":
        return db.query(Customer).filter(Customer.phone == data["phone"]).first()
    if entity_type == "table":
        return db.query(Table).filter(Table.number == data["number"]).first()
    if entity_type == "room":
        return db.query(Room).filter(Room.name == data["name"]).first()
    if entity_type == "sofa_area":
        return db.query(SofaArea).filter(SofaArea.name == data["name"]).first()
    if entity_type == "discount" and data.get("discount_code"):
        return db.query(Discount).filter(Discount.discount_code == data["discount_code"]).first()
    if entity_type == "order":
        return db.query(Order).filter(Order.order_number == data["order_number"]).first()
    if entity_type == "payment":
        order = db.query(Order).filter(Order.uuid == data.get("order_uuid")).first()
        if order:
            return db.query(Payment).filter(Payment.order_id == order.id).first()
    if entity_type == "order_inventory_deduction":
        order = db.query(Order).filter(Order.uuid == data.get("order_uuid")).first()
        inv = db.query(Inventory).filter(Inventory.uuid == data.get("inventory_uuid")).first()
        if order and inv:
            return (
                db.query(OrderInventoryDeduction)
                .filter(
                    OrderInventoryDeduction.order_id == order.id,
                    OrderInventoryDeduction.inventory_id == inv.id,
                )
                .first()
            )
    return None


def _resolve_fk(db: Session, model: Any, record_uuid: str | None) -> int | None:
    if not record_uuid:
        return None
    row = db.query(model.id).filter(model.uuid == record_uuid).first()
    return row[0] if row else None


def _parse_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    return None


def _parse_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value[:10])
    return None


def _apply_payload_to_target(
    target_db: Session,
    entity_type: str,
    data: dict[str, Any],
    existing_obj: Any = None,
) -> Any:
    now = _utcnow()
    model = MODEL_MAP[entity_type]
    obj = existing_obj or model()

    if entity_type != "setting":
        payload_uuid = data.get("uuid")
        if not payload_uuid:
            raise ValueError(f"Cannot apply {entity_type} payload without a UUID.")
        existing_uuid = getattr(obj, "uuid", None)
        if existing_uuid and existing_uuid != payload_uuid:
            raise ValueError(
                f"Refusing to replace the UUID of an existing {entity_type} record."
            )
        obj.uuid = payload_uuid

    if entity_type == "user":
        obj.username = data["username"]
        obj.email = data["email"]
        obj.hashed_password = data["hashed_password"]
        obj.is_active = bool(data.get("is_active", True))
        obj.role = data.get("role", "cashier")
        obj.full_name = data.get("full_name")
        obj.phone = data.get("phone")
        obj.profile_image = data.get("profile_image")
        if data.get("joined_at"):
            obj.joined_at = _parse_dt(data["joined_at"])
        if data.get("last_login"):
            obj.last_login = _parse_dt(data["last_login"])
        obj.notification_preferences = data.get("notification_preferences") or {"email": True, "in_app": True}
        obj.token_version = int(data.get("token_version", 0))
    elif entity_type == "building":
        obj.name = data["name"]
    elif entity_type == "floor":
        building_id = _resolve_fk(target_db, Building, data.get("building_uuid"))
        if building_id is None:
            raise ValueError("Parent building not yet synced.")
        obj.building_id = building_id
        obj.number = int(data["number"])
        obj.name = data["name"]
    elif entity_type == "category":
        obj.name = data["name"]
        obj.description = data.get("description")
        obj.icon = data.get("icon")
        obj.status = data.get("status", "Active")
    elif entity_type == "inventory":
        obj.item_name = data["item_name"]
        obj.category = data["category"]
        obj.quantity = float(data["quantity"])
        obj.unit = data["unit"]
        obj.min_stock_level = float(data["min_stock_level"])
        obj.last_updated = _parse_dt(data.get("last_updated")) or now
    elif entity_type == "menu":
        category_id = _resolve_fk(target_db, Category, data.get("category_uuid"))
        if category_id is None:
            raise ValueError("Parent category not yet synced.")
        obj.code = data["code"]
        obj.category_id = category_id
        obj.name = data["name"]
        obj.price = float(data["price"])
        obj.description = data.get("description")
        obj.image = data.get("image")
        obj.status = bool(data.get("status", True))
    elif entity_type == "menu_recipe":
        menu_id = _resolve_fk(target_db, Menu, data.get("menu_uuid"))
        inv_id = _resolve_fk(target_db, Inventory, data.get("inventory_uuid"))
        if menu_id is None or inv_id is None:
            raise ValueError("Recipe parent menu or inventory item not yet synced.")
        obj.menu_id = menu_id
        obj.inventory_id = inv_id
        obj.quantity_required = float(data["quantity_required"])
    elif entity_type == "customer":
        obj.name = data["name"]
        obj.phone = data["phone"]
        obj.email = data.get("email")
        obj.is_regular = bool(data.get("is_regular", False))
        obj.visit_count = int(data.get("visit_count", 0))
    elif entity_type == "table":
        obj.number = data["number"]
        obj.capacity = int(data["capacity"])
        obj.status = data.get("status", "Available")
        obj.floor = data.get("floor", "Ground Floor")
    elif entity_type == "room":
        obj.name = data["name"]
        obj.capacity = int(data.get("capacity", 1))
        obj.price_per_hour = float(data.get("price_per_hour", 0.0))
        obj.status = data.get("status", "Available")
        obj.floor = data.get("floor")
    elif entity_type == "sofa_area":
        obj.name = data["name"]
        obj.floor = data.get("floor", "Ground Floor")
        obj.capacity = int(data.get("capacity", 4))
        obj.status = data.get("status", "Available")
    elif entity_type == "booking":
        room_id = _resolve_fk(target_db, Room, data.get("room_uuid"))
        if room_id is None:
            raise ValueError("Parent room not yet synced.")
        obj.room_id = room_id
        obj.customer_name = data["customer_name"]
        obj.customer_phone = data.get("customer_phone")
        obj.start_time = _parse_dt(data["start_time"])
        obj.end_time = _parse_dt(data["end_time"])
        obj.status = data.get("status", "Pending")
        obj.payment_status = data.get("payment_status", "Unpaid")
        obj.payment_note = data.get("payment_note")
        obj.total_price = float(data.get("total_price", 0.0))
        if data.get("created_at") and existing_obj is None:
            obj.created_at = _parse_dt(data["created_at"])
    elif entity_type == "discount":
        obj.name = data["name"]
        obj.discount_type = data["discount_type"]
        obj.menu_id = _resolve_fk(target_db, Menu, data.get("menu_uuid"))
        obj.target_type = data.get("target_type", "all_products")
        obj.scope_type = data.get("scope_type")
        obj.discount_code = data.get("discount_code")
        obj.discount_value = float(data["discount_value"])
        obj.discount_unit = data["discount_unit"]
        obj.minimum_purchase = data.get("minimum_purchase")
        obj.maximum_discount = data.get("maximum_discount")
        obj.buy_quantity = data.get("buy_quantity")
        obj.get_quantity = data.get("get_quantity")
        obj.start_date = _parse_date(data["start_date"])
        obj.end_date = _parse_date(data["end_date"])
        obj.is_active = bool(data.get("is_active", True))
        obj.description = data.get("description")
        target_db.add(obj)
        target_db.flush()
        cat_uuids = data.get("category_uuids") or []
        menu_uuids = data.get("menu_uuids") or []
        obj.category_targets = (
            target_db.query(Category).filter(Category.uuid.in_(cat_uuids)).all()
            if cat_uuids
            else []
        )
        obj.product_targets = (
            target_db.query(Menu).filter(Menu.uuid.in_(menu_uuids)).all()
            if menu_uuids
            else []
        )
    elif entity_type == "order":
        obj.order_number = data["order_number"]
        obj.table_id = _resolve_fk(target_db, Table, data.get("table_uuid"))
        obj.customer_id = _resolve_fk(target_db, Customer, data.get("customer_uuid"))
        obj.booking_id = _resolve_fk(target_db, Booking, data.get("booking_uuid"))
        obj.subtotal_amount = float(data.get("subtotal_amount", 0.0))
        obj.discount_amount = float(data.get("discount_amount", 0.0))
        obj.promotion_code = data.get("promotion_code")
        obj.total_amount = float(data.get("total_amount", 0.0))
        obj.status = data.get("status", "Pending")
        if data.get("created_at") and existing_obj is None:
            obj.created_at = _parse_dt(data["created_at"])
    elif entity_type == "order_item":
        order_id = _resolve_fk(target_db, Order, data.get("order_uuid"))
        menu_id = _resolve_fk(target_db, Menu, data.get("menu_uuid"))
        if order_id is None or menu_id is None:
            raise ValueError("Parent order or menu not yet synced.")
        obj.order_id = order_id
        obj.menu_id = menu_id
        obj.quantity = int(data["quantity"])
        obj.subtotal = float(data["subtotal"])
        obj.discount_amount = float(data.get("discount_amount", 0.0))
        obj.discount_name = data.get("discount_name")
        obj.discount_type = data.get("discount_type")
        obj.discount_value = data.get("discount_value")
        obj.discount_unit = data.get("discount_unit")
    elif entity_type == "order_inventory_deduction":
        order_id = _resolve_fk(target_db, Order, data.get("order_uuid"))
        inv_id = _resolve_fk(target_db, Inventory, data.get("inventory_uuid"))
        if order_id is None or inv_id is None:
            raise ValueError("Deduction parent order or inventory not yet synced.")
        obj.order_id = order_id
        obj.inventory_id = inv_id
        obj.quantity_deducted = float(data["quantity_deducted"])
        obj.restored = bool(data.get("restored", False))
        obj.restored_at = _parse_dt(data.get("restored_at"))
        if data.get("created_at") and existing_obj is None:
            obj.created_at = _parse_dt(data["created_at"])
    elif entity_type == "payment":
        order_id = _resolve_fk(target_db, Order, data.get("order_uuid"))
        if order_id is None:
            raise ValueError("Payment parent order not yet synced.")
        obj.order_id = order_id
        obj.exchange_rate = float(data["exchange_rate"])
        obj.amount_received = float(data["amount_received"])
        obj.payment_currency = data["payment_currency"]
        obj.change_usd = float(data["change_usd"])
        obj.change_khr = float(data["change_khr"])
        if data.get("created_at") and existing_obj is None:
            obj.created_at = _parse_dt(data["created_at"])
    elif entity_type == "expense":
        obj.title = data["title"]
        obj.amount = float(data["amount"])
        obj.category = data["category"]
        obj.description = data.get("description")
        if data.get("created_at") and existing_obj is None:
            obj.created_at = _parse_dt(data["created_at"])
    elif entity_type == "setting":
        obj.key = data["key"]
        obj.value = data["value"]

    if hasattr(obj, "sync_status"):
        obj.sync_status = "synced"
    if hasattr(obj, "last_synced_at"):
        obj.last_synced_at = now
    if hasattr(obj, "updated_at"):
        obj.updated_at = now

    target_db.add(obj)
    target_db.flush()
    return obj


def _record_conflict(
    local_db: Session,
    entity_type: str,
    entity_uuid: str,
    local_id: str | None,
    remote_id: str | None,
    local_data: dict[str, Any],
    remote_data: dict[str, Any],
    local_updated_at: datetime | None,
    remote_updated_at: datetime | None,
) -> SyncConflict:
    existing = (
        local_db.query(SyncConflict)
        .filter(
            SyncConflict.entity_type == entity_type,
            SyncConflict.entity_uuid == entity_uuid,
            SyncConflict.status == "open",
        )
        .first()
    )
    now = _utcnow()
    if existing is not None:
        existing.local_data = local_data
        existing.remote_data = remote_data
        existing.local_updated_at = local_updated_at
        existing.remote_updated_at = remote_updated_at
        local_db.add(existing)
        return existing

    conflict = SyncConflict(
        entity_type=entity_type,
        entity_uuid=entity_uuid,
        local_id=local_id,
        remote_id=remote_id,
        display_name=_display_name_for(entity_type, local_data or remote_data),
        local_data=local_data,
        remote_data=remote_data,
        local_updated_at=local_updated_at,
        remote_updated_at=remote_updated_at,
        status="open",
        created_at=now,
    )
    local_db.add(conflict)
    return conflict


def _record_local_tombstone(
    local_db: Session,
    event_uuid: str,
    entity_type: str,
    record_uuid: str,
    created_at: datetime,
) -> None:
    if (
        local_db.query(SyncTombstone)
        .filter(SyncTombstone.event_uuid == event_uuid)
        .first()
        is None
    ):
        local_db.add(
            SyncTombstone(
                event_uuid=event_uuid,
                entity_type=entity_type,
                record_uuid=record_uuid,
                created_at=created_at,
            )
        )


def _push_one_outbox_item(local_db: Session, cloud_db: Session, outbox: SyncOutbox) -> str:
    entity_type = outbox.entity_type
    data = dict(outbox.payload or {})
    now = _utcnow()

    if outbox.operation == "delete":
        cloud_tombstone = cloud_db.query(SyncTombstone).filter(
            SyncTombstone.event_uuid == outbox.uuid
        ).first()
        if cloud_tombstone is None:
            cloud_db.add(
                SyncTombstone(
                    event_uuid=outbox.uuid,
                    entity_type=entity_type,
                    record_uuid=outbox.record_uuid,
                    created_at=outbox.created_at or now,
                )
            )
        _record_local_tombstone(
            local_db,
            outbox.uuid,
            entity_type,
            outbox.record_uuid,
            outbox.created_at or now,
        )
        cloud_obj = _find_by_uuid_or_natural_key(cloud_db, entity_type, data)
        if cloud_obj is not None:
            cloud_db.delete(cloud_obj)
        cloud_db.flush()
        outbox.status = "synced"
        outbox.synced_at = now
        outbox.last_error = None
        local_db.add(outbox)
        return "pushed"

    cloud_obj = _find_by_uuid_or_natural_key(cloud_db, entity_type, data)
    if cloud_obj is None:
        cloud_tombstone = (
            cloud_db.query(SyncTombstone)
            .filter(
                SyncTombstone.entity_type == entity_type,
                SyncTombstone.record_uuid == outbox.record_uuid,
            )
            .order_by(SyncTombstone.created_at.desc(), SyncTombstone.id.desc())
            .first()
        )
        if cloud_tombstone is not None:
            local_obj = _find_by_uuid_or_natural_key(local_db, entity_type, data)
            local_data = (
                _serialize_entity(entity_type, local_obj)
                if local_obj is not None
                else data
            )
            _record_conflict(
                local_db=local_db,
                entity_type=entity_type,
                entity_uuid=outbox.record_uuid,
                local_id=str(outbox.local_id or ""),
                remote_id="deleted",
                local_data=local_data,
                remote_data={
                    "uuid": outbox.record_uuid,
                    "_deleted": True,
                    "deleted_at": cloud_tombstone.created_at.isoformat()
                    if cloud_tombstone.created_at
                    else None,
                },
                local_updated_at=getattr(local_obj, "updated_at", None),
                remote_updated_at=cloud_tombstone.created_at,
            )
            if local_obj is not None and hasattr(local_obj, "sync_status"):
                local_obj.sync_status = "conflict"
                local_db.add(local_obj)
            outbox.status = "conflict"
            outbox.last_error = "The cloud record was deleted while this local change was pending."
            local_db.add(outbox)
            return "conflict"

    payload_uuid = data.get("uuid")
    cloud_uuid = getattr(cloud_obj, "uuid", None)
    if payload_uuid and cloud_uuid and str(payload_uuid) != str(cloud_uuid):
        local_obj = _find_by_uuid_or_natural_key(local_db, entity_type, data)
        local_uuid = getattr(local_obj, "uuid", None)
        local_data = (
            _serialize_entity(entity_type, local_obj)
            if local_obj is not None and str(local_uuid) == str(payload_uuid)
            else data
        )
        remote_data = _serialize_entity(entity_type, cloud_obj)
        _record_conflict(
            local_db=local_db,
            entity_type=entity_type,
            entity_uuid=str(payload_uuid),
            local_id=str(
                outbox.local_id
                or getattr(local_obj, "id", getattr(local_obj, "key", ""))
            ),
            remote_id=str(getattr(cloud_obj, "id", getattr(cloud_obj, "key", ""))),
            local_data=local_data,
            remote_data=remote_data,
            local_updated_at=getattr(local_obj, "updated_at", None),
            remote_updated_at=getattr(cloud_obj, "updated_at", None),
        )
        if local_obj is not None and str(local_uuid) == str(payload_uuid):
            if hasattr(local_obj, "sync_status"):
                local_obj.sync_status = "conflict"
                local_db.add(local_obj)
        outbox.status = "conflict"
        outbox.last_error = (
            "The cloud natural key belongs to a different UUID; manual resolution is required."
        )
        local_db.add(outbox)
        return "conflict"

    # Special idempotent delta handling for inventory logs (prevents double deduction/addition!)
    if entity_type == "inventory_log":
        existing_log = (
            cloud_db.query(InventoryLog)
            .filter(InventoryLog.uuid == data["uuid"])
            .first()
        )
        if existing_log is None:
            inv_id = _resolve_fk(cloud_db, Inventory, data.get("inventory_uuid"))
            if inv_id is None:
                raise ValueError("Inventory item not yet synced to cloud.")
            cloud_inv = (
                cloud_db.query(Inventory)
                .filter(Inventory.id == inv_id)
                .with_for_update()
                .first()
            )
            amount = float(data["amount"])
            action = data["action"]
            prev_qty = float(cloud_inv.quantity or 0.0)
            if action in {"add", "restore"}:
                new_qty = round(prev_qty + amount, 6)
            elif action == "deduct":
                if prev_qty + 1e-9 < amount:
                    # Conflict: cloud stock would go negative!
                    _record_conflict(
                        local_db=local_db,
                        entity_type="inventory",
                        entity_uuid=cloud_inv.uuid,
                        local_id=str(cloud_inv.id),
                        remote_id=str(cloud_inv.id),
                        local_data={
                            "uuid": cloud_inv.uuid,
                            "item_name": cloud_inv.item_name,
                            "requested_deduction": amount,
                            "local_new_quantity": data.get("new_quantity"),
                        },
                        remote_data=_serialize_entity("inventory", cloud_inv),
                        local_updated_at=outbox.updated_at,
                        remote_updated_at=getattr(cloud_inv, "updated_at", None),
                    )
                    outbox.status = "conflict"
                    outbox.last_error = (
                        f"Cloud inventory for {cloud_inv.item_name} ({prev_qty} {cloud_inv.unit}) "
                        f"is insufficient for offline deduction ({amount} {cloud_inv.unit})."
                    )
                    local_db.add(outbox)
                    return "conflict"
                new_qty = round(max(0.0, prev_qty - amount), 6)
            else:
                new_qty = prev_qty

            cloud_inv.quantity = new_qty
            cloud_inv.last_updated = now
            cloud_inv.updated_at = now
            cloud_inv.sync_status = "synced"
            cloud_inv.last_synced_at = now
            cloud_db.add(cloud_inv)

            cloud_log = InventoryLog(
                uuid=data["uuid"],
                inventory_id=cloud_inv.id,
                action=action,
                amount=amount,
                previous_quantity=prev_qty,
                new_quantity=new_qty,
                performed_by=data.get("performed_by", "Sync"),
                created_at=_parse_dt(data.get("created_at")) or now,
                sync_status="synced",
                last_synced_at=now,
            )
            cloud_db.add(cloud_log)
            cloud_db.flush()

            # Refresh local inventory hash if synced
            local_inv = local_db.query(Inventory).filter(Inventory.uuid == cloud_inv.uuid).first()
            if local_inv is not None:
                local_inv.sync_status = "synced"
                local_inv.last_synced_at = now
                local_inv.last_synced_hash = compute_entity_hash("inventory", cloud_inv)
                local_db.add(local_inv)

        local_log = local_db.query(InventoryLog).filter(InventoryLog.uuid == data["uuid"]).first()
        if local_log is not None:
            local_log.sync_status = "synced"
            local_log.last_synced_at = now
            local_db.add(local_log)

        outbox.status = "synced"
        outbox.synced_at = now
        outbox.last_error = None
        local_db.add(outbox)
        return "pushed"

    # Special idempotency for payments (one payment per order_id!)
    if entity_type == "payment":
        existing_payment = _find_by_uuid_or_natural_key(cloud_db, "payment", data)
        if existing_payment is None:
            _apply_payload_to_target(cloud_db, "payment", data)
        local_payment = local_db.query(Payment).filter(Payment.uuid == data["uuid"]).first()
        if local_payment is not None:
            local_payment.sync_status = "synced"
            local_payment.last_synced_at = now
            local_db.add(local_payment)
        outbox.status = "synced"
        outbox.synced_at = now
        outbox.last_error = None
        local_db.add(outbox)
        return "pushed"

    local_obj = _find_by_uuid_or_natural_key(local_db, entity_type, data)
    cloud_obj = _find_by_uuid_or_natural_key(cloud_db, entity_type, data)

    # Check conflicts for mutable records when remote row exists
    if cloud_obj is not None and local_obj is not None and entity_type in MUTABLE_CONFLICT_ENTITIES:
        remote_data = _serialize_entity(entity_type, cloud_obj)
        local_data = _serialize_entity(entity_type, local_obj)
        remote_hash = compute_entity_hash(entity_type, cloud_obj)
        local_hash = compute_entity_hash(entity_type, local_obj)
        base_hash = getattr(local_obj, "last_synced_hash", None)

        if (base_hash is not None and remote_hash != base_hash and remote_hash != local_hash) or (
            base_hash is None and remote_hash != local_hash
        ):
            _record_conflict(
                local_db=local_db,
                entity_type=entity_type,
                entity_uuid=getattr(local_obj, "uuid", data.get("key", "")),
                local_id=str(getattr(local_obj, "id", getattr(local_obj, "key", ""))),
                remote_id=str(getattr(cloud_obj, "id", getattr(cloud_obj, "key", ""))),
                local_data=local_data,
                remote_data=remote_data,
                local_updated_at=getattr(local_obj, "updated_at", None),
                remote_updated_at=getattr(cloud_obj, "updated_at", None),
            )
            local_obj.sync_status = "conflict"
            outbox.status = "conflict"
            outbox.last_error = "Local and cloud records modified independently."
            local_db.add(local_obj)
            local_db.add(outbox)
            return "conflict"

    # Order conflict check
    if entity_type == "order" and cloud_obj is not None and local_obj is not None:
        remote_hash = compute_entity_hash("order", cloud_obj)
        local_hash = compute_entity_hash("order", local_obj)
        base_hash = getattr(local_obj, "last_synced_hash", None)
        if base_hash is not None and remote_hash != base_hash and remote_hash != local_hash:
            _record_conflict(
                local_db=local_db,
                entity_type="order",
                entity_uuid=local_obj.uuid,
                local_id=str(local_obj.id),
                remote_id=str(cloud_obj.id),
                local_data=_serialize_entity("order", local_obj),
                remote_data=_serialize_entity("order", cloud_obj),
                local_updated_at=local_obj.updated_at,
                remote_updated_at=cloud_obj.updated_at,
            )
            local_obj.sync_status = "conflict"
            outbox.status = "conflict"
            outbox.last_error = "Order changed in both local and cloud databases."
            local_db.add(local_obj)
            local_db.add(outbox)
            return "conflict"

    # Apply payload from latest local_obj if present, else from outbox snapshot
    effective_data = _serialize_entity(entity_type, local_obj) if local_obj is not None else data
    saved_cloud = _apply_payload_to_target(cloud_db, entity_type, effective_data, existing_obj=cloud_obj)
    synced_hash = compute_entity_hash(entity_type, saved_cloud)

    if local_obj is not None:
        if hasattr(local_obj, "sync_status"):
            local_obj.sync_status = "synced"
        if hasattr(local_obj, "last_synced_at"):
            local_obj.last_synced_at = now
        if hasattr(local_obj, "last_synced_hash"):
            local_obj.last_synced_hash = synced_hash
        local_db.add(local_obj)

    outbox.status = "synced"
    outbox.synced_at = now
    outbox.last_error = None
    local_db.add(outbox)
    return "pushed"


PULL_ENTITIES = (
    "user",
    "building",
    "floor",
    "category",
    "inventory",
    "menu",
    "menu_recipe",
    "customer",
    "table",
    "room",
    "sofa_area",
    "booking",
    "discount",
    "order",
    "order_item",
    "order_inventory_deduction",
    "payment",
    "inventory_log",
    "expense",
    "setting",
)


def _query_remote_rows(cloud_db: Session, entity_type: str):
    model = MODEL_MAP[entity_type]
    query = cloud_db.query(model)
    if entity_type == "floor":
        query = query.options(selectinload(Floor.building))
    elif entity_type == "menu":
        query = query.options(selectinload(Menu.category))
    elif entity_type == "menu_recipe":
        query = query.options(selectinload(MenuRecipeItem.menu), selectinload(MenuRecipeItem.inventory))
    elif entity_type == "booking":
        query = query.options(selectinload(Booking.room))
    elif entity_type == "discount":
        query = query.options(
            selectinload(Discount.menu),
            selectinload(Discount.category_targets),
            selectinload(Discount.product_targets),
        )
    elif entity_type == "order":
        query = query.options(
            selectinload(Order.table),
            selectinload(Order.customer),
            selectinload(Order.booking),
        )
    elif entity_type == "order_item":
        query = query.options(selectinload(OrderItem.order), selectinload(OrderItem.menu))
    elif entity_type == "order_inventory_deduction":
        query = query.options(
            selectinload(OrderInventoryDeduction.order),
            selectinload(OrderInventoryDeduction.inventory),
        )
    elif entity_type == "payment":
        query = query.options(selectinload(Payment.order))
    elif entity_type == "inventory_log":
        query = query.options(selectinload(InventoryLog.inventory))
    return query.all()


def _is_newer_timestamp(local_value: datetime | None, remote_value: datetime | None) -> bool:
    if local_value is None or remote_value is None:
        return False
    if local_value.tzinfo is None:
        local_value = local_value.replace(tzinfo=timezone.utc)
    if remote_value.tzinfo is None:
        remote_value = remote_value.replace(tzinfo=timezone.utc)
    return local_value > remote_value


def _soft_delete_local_object(
    local_db: Session,
    entity_type: str,
    local_obj: Any,
    deleted_at: datetime,
) -> None:
    if entity_type == "user":
        local_obj.is_active = False
    elif entity_type == "category":
        local_obj.status = "Archived"
    elif entity_type == "inventory":
        local_obj.quantity = 0.0
        local_obj.last_updated = deleted_at
    elif entity_type == "menu":
        local_obj.status = False
    elif entity_type == "menu_recipe":
        if local_obj.menu is not None:
            local_obj.menu.status = False
            local_db.add(local_obj.menu)
    elif entity_type in {"table", "room", "sofa_area"}:
        local_obj.status = "Maintenance"
    elif entity_type == "booking":
        local_obj.status = "Cancelled"
    elif entity_type == "discount":
        local_obj.is_active = False
    elif entity_type == "order" and local_obj.status != "Paid":
        local_obj.status = "Cancelled"
    elif entity_type == "order_item" and local_obj.order is not None:
        if local_obj.order.status != "Paid":
            local_obj.order.status = "Cancelled"
            local_db.add(local_obj.order)

    if hasattr(local_obj, "sync_status"):
        local_obj.sync_status = "deleted"
    if hasattr(local_obj, "last_synced_at"):
        local_obj.last_synced_at = deleted_at
    if hasattr(local_obj, "updated_at"):
        local_obj.updated_at = deleted_at
    local_db.add(local_obj)


def _pull_cloud_updates(local_db: Session, cloud_db: Session) -> tuple[int, int]:
    pulled = 0
    conflicts = 0
    now = _utcnow()

    cloud_tombstones = (
        cloud_db.query(SyncTombstone)
        .order_by(SyncTombstone.created_at.asc(), SyncTombstone.id.asc())
        .all()
    )
    processed_tombstone_ids = {
        row[0]
        for row in local_db.query(SyncTombstone.event_uuid).all()
    }
    for tombstone in cloud_tombstones:
        if tombstone.event_uuid in processed_tombstone_ids:
            continue
        if tombstone.entity_type not in MODEL_MAP:
            continue
        tombstone_data = {"uuid": tombstone.record_uuid}

        if _find_by_uuid_or_natural_key(
            cloud_db,
            tombstone.entity_type,
            tombstone_data,
        ) is not None:
            _record_local_tombstone(
                local_db,
                tombstone.event_uuid,
                tombstone.entity_type,
                tombstone.record_uuid,
                tombstone.created_at,
            )
            continue

        local_obj = _find_by_uuid_or_natural_key(
            local_db,
            tombstone.entity_type,
            tombstone_data,
        )
        if local_obj is None or getattr(local_obj, "sync_status", None) == "deleted":
            _record_local_tombstone(
                local_db,
                tombstone.event_uuid,
                tombstone.entity_type,
                tombstone.record_uuid,
                tombstone.created_at,
            )
            continue

        pending_local_events = (
            local_db.query(SyncOutbox)
            .filter(
                SyncOutbox.entity_type == tombstone.entity_type,
                SyncOutbox.record_uuid == tombstone.record_uuid,
                SyncOutbox.status.in_(["pending", "failed", "conflict"]),
            )
            .all()
        )
        local_updated_at = getattr(local_obj, "updated_at", None)
        has_local_changes = (
            bool(pending_local_events)
            or getattr(local_obj, "sync_status", "synced")
            in {"pending", "failed", "conflict"}
            or _is_newer_timestamp(local_updated_at, tombstone.created_at)
        )
        if has_local_changes:
            local_data = _serialize_entity(tombstone.entity_type, local_obj)
            _record_conflict(
                local_db=local_db,
                entity_type=tombstone.entity_type,
                entity_uuid=tombstone.record_uuid,
                local_id=str(getattr(local_obj, "id", getattr(local_obj, "key", ""))),
                remote_id="deleted",
                local_data=local_data,
                remote_data={
                    "uuid": tombstone.record_uuid,
                    "_deleted": True,
                    "deleted_at": tombstone.created_at.isoformat()
                    if tombstone.created_at
                    else None,
                },
                local_updated_at=local_updated_at,
                remote_updated_at=tombstone.created_at,
            )
            if hasattr(local_obj, "sync_status"):
                local_obj.sync_status = "conflict"
                local_db.add(local_obj)
            for event in pending_local_events:
                event.status = "conflict"
                event.last_error = "The cloud record was deleted while this local change was pending."
                local_db.add(event)
            _record_local_tombstone(
                local_db,
                tombstone.event_uuid,
                tombstone.entity_type,
                tombstone.record_uuid,
                tombstone.created_at,
            )
            conflicts += 1
            continue

        _soft_delete_local_object(
            local_db,
            tombstone.entity_type,
            local_obj,
            tombstone.created_at or now,
        )
        _record_local_tombstone(
            local_db,
            tombstone.event_uuid,
            tombstone.entity_type,
            tombstone.record_uuid,
            tombstone.created_at,
        )
        pulled += 1

    # Track pending inventory_log targets so we don't clobber unpushed local stock deltas
    pending_inv_uuids = {
        row[0]
        for row in local_db.query(SyncOutbox.payload)
        .filter(
            SyncOutbox.entity_type == "inventory_log",
            SyncOutbox.status.in_(["pending", "failed", "conflict"]),
        )
        .all()
        if isinstance(row[0], dict) and row[0].get("inventory_uuid")
    }
    pending_deletes = {
        (row.entity_type, row.record_uuid)
        for row in local_db.query(SyncOutbox)
        .filter(
            SyncOutbox.operation == "delete",
            SyncOutbox.status.in_(["pending", "failed", "conflict"]),
        )
        .all()
    }

    for entity_type in PULL_ENTITIES:
        remote_rows = _query_remote_rows(cloud_db, entity_type)
        for remote_obj in remote_rows:
            remote_uuid = getattr(remote_obj, "uuid", None) or getattr(remote_obj, "key", None)
            if (entity_type, str(remote_uuid)) in pending_deletes:
                continue

            remote_data = _serialize_entity(entity_type, remote_obj)
            remote_hash = compute_entity_hash(entity_type, remote_obj)

            local_obj = _find_by_uuid_or_natural_key(local_db, entity_type, remote_data)
            if local_obj is None:
                try:
                    saved_local = _apply_payload_to_target(local_db, entity_type, remote_data)
                    if hasattr(saved_local, "last_synced_hash"):
                        saved_local.last_synced_hash = remote_hash
                    pulled += 1
                except ValueError:
                    # Parent not ready yet; skip until next pass
                    continue
                continue

            local_uuid = getattr(local_obj, "uuid", None)
            if (
                remote_uuid
                and local_uuid
                and str(remote_uuid) != str(local_uuid)
            ):
                _record_conflict(
                    local_db=local_db,
                    entity_type=entity_type,
                    entity_uuid=str(remote_uuid),
                    local_id=str(getattr(local_obj, "id", getattr(local_obj, "key", ""))),
                    remote_id=str(getattr(remote_obj, "id", getattr(remote_obj, "key", ""))),
                    local_data=_serialize_entity(entity_type, local_obj),
                    remote_data=remote_data,
                    local_updated_at=getattr(local_obj, "updated_at", None),
                    remote_updated_at=getattr(remote_obj, "updated_at", None),
                )
                if hasattr(local_obj, "sync_status"):
                    local_obj.sync_status = "conflict"
                    local_db.add(local_obj)
                conflicts += 1
                continue

            # If local is awaiting sync or conflicted, check before touching
            local_status = getattr(local_obj, "sync_status", "synced")
            local_hash = compute_entity_hash(entity_type, local_obj)

            if entity_type == "inventory" and remote_data.get("uuid") in pending_inv_uuids:
                continue

            if local_status in {"pending", "failed", "conflict"}:
                base_hash = getattr(local_obj, "last_synced_hash", None)
                if (
                    entity_type in MUTABLE_CONFLICT_ENTITIES
                    and remote_hash != local_hash
                    and (base_hash is None or remote_hash != base_hash)
                ):
                    _record_conflict(
                        local_db=local_db,
                        entity_type=entity_type,
                        entity_uuid=str(remote_uuid),
                        local_id=str(getattr(local_obj, "id", getattr(local_obj, "key", ""))),
                        remote_id=str(getattr(remote_obj, "id", getattr(remote_obj, "key", ""))),
                        local_data=_serialize_entity(entity_type, local_obj),
                        remote_data=remote_data,
                        local_updated_at=getattr(local_obj, "updated_at", None),
                        remote_updated_at=getattr(remote_obj, "updated_at", None),
                    )
                    local_obj.sync_status = "conflict"
                    local_db.add(local_obj)
                    conflicts += 1
                continue

            # Local is synced: update local if remote differs or hash not initialized
            if remote_hash != local_hash or getattr(local_obj, "last_synced_hash", None) is None:
                if entity_type == "inventory_log":
                    # Existing immutable log already present
                    continue
                _apply_payload_to_target(local_db, entity_type, remote_data, existing_obj=local_obj)
                if hasattr(local_obj, "last_synced_hash"):
                    local_obj.last_synced_hash = remote_hash
                if hasattr(local_obj, "last_synced_at"):
                    local_obj.last_synced_at = now
                local_db.add(local_obj)
                if remote_hash != local_hash:
                    pulled += 1

    local_db.flush()
    return pulled, conflicts


def run_sync(force_pull: bool = True) -> dict[str, Any]:
    """
    Execute a full synchronization cycle:
    1. Check NeonDB connectivity.
    2. Ensure cloud schema has sync metadata columns.
    3. Push pending/failed local outbox operations in topological order (detecting conflicts).
    4. Pull remote updates from NeonDB into local SQLite.
    """
    global _cloud_schema_initialized

    if settings.API_DATABASE_MODE == "postgres":
        reachable, error = check_cloud_connectivity()
        status = "ONLINE" if reachable else "OFFLINE"
        summary = {
            "status": status,
            "is_online": reachable,
            "cloud_configured": True,
            "cloud_target": "PostgreSQL Primary",
            "local_storage": "PostgreSQL Primary",
            "pending_count": 0,
            "synced_count": 0,
            "failed_count": 0,
            "conflict_count": 0,
        }
        return {
            "status": status,
            "pushed_count": 0,
            "pulled_count": 0,
            "failed_count": 0,
            "conflict_count": 0,
            "message": (
                "PostgreSQL-primary mode is active; local-to-cloud synchronization is disabled."
                if reachable
                else f"Primary PostgreSQL database is unreachable: {error or 'connection failed'}"
            ),
            "sync_status": summary,
        }

    if not _sync_lock.acquire(blocking=False):
        with LocalSessionLocal() as db:
            return {
                "status": "SYNCING",
                "pushed_count": 0,
                "pulled_count": 0,
                "failed_count": 0,
                "conflict_count": 0,
                "message": "Synchronization is already in progress.",
                "sync_status": get_sync_status_summary(db),
            }

    try:
        reachable, err = check_cloud_connectivity()
        if not reachable:
            with LocalSessionLocal() as db:
                state = _get_or_create_sync_state(db)
                state.status = "OFFLINE"
                state.is_online = 0
                state.last_attempt_at = _utcnow()
                state.last_error = "No internet connection or NeonDB unreachable."
                db.add(state)
                db.commit()
                return {
                    "status": "OFFLINE",
                    "pushed_count": 0,
                    "pulled_count": 0,
                    "failed_count": 0,
                    "conflict_count": 0,
                    "message": "Offline mode: changes remain saved locally in SQLite.",
                    "sync_status": get_sync_status_summary(db),
                }

        with LocalSessionLocal() as db:
            state = _get_or_create_sync_state(db)
            state.status = "SYNCING"
            state.is_online = 1
            state.last_attempt_at = _utcnow()
            db.add(state)
            db.commit()

        if not _cloud_schema_initialized:
            ensure_cloud_schema(cloud_engine)
            _cloud_schema_initialized = True

        pushed = 0
        pulled = 0
        failed = 0
        conflicts = 0
        last_error = None

        with LocalSessionLocal() as local_db:
            pending_items = (
                local_db.query(SyncOutbox)
                .filter(SyncOutbox.status.in_(["pending", "failed"]))
                .order_by(SyncOutbox.id.asc())
                .all()
            )
            pending_items.sort(
                key=lambda item: (ENTITY_PRIORITY.get(item.entity_type, 999), item.id)
            )

            for item in pending_items:
                try:
                    with CloudSessionLocal() as cloud_db:
                        outcome = _push_one_outbox_item(local_db, cloud_db, item)
                        cloud_db.commit()
                    local_db.commit()
                    if outcome == "pushed":
                        pushed += 1
                    elif outcome == "conflict":
                        conflicts += 1
                except Exception as exc:
                    logger.warning(
                        "Failed syncing outbox item %s (%s/%s): %s",
                        item.id,
                        item.entity_type,
                        item.record_uuid,
                        exc,
                    )
                    local_db.rollback()
                    item_db = local_db.query(SyncOutbox).filter(SyncOutbox.id == item.id).first()
                    if item_db is not None:
                        item_db.status = "failed"
                        item_db.retry_count = int(item_db.retry_count or 0) + 1
                        item_db.last_error = str(exc)[:500]
                        item_db.updated_at = _utcnow()
                        local_db.add(item_db)
                        local_db.commit()
                    failed += 1
                    last_error = str(exc)[:300]

            if force_pull:
                try:
                    with CloudSessionLocal() as cloud_db:
                        pulled_count, pull_conflicts = _pull_cloud_updates(local_db, cloud_db)
                        pulled += pulled_count
                        conflicts += pull_conflicts
                    local_db.commit()
                except Exception as exc:
                    logger.warning("Failed pulling cloud updates: %s", exc)
                    local_db.rollback()
                    failed += 1
                    last_error = str(exc)[:300]

            state = _get_or_create_sync_state(local_db)
            now = _utcnow()
            open_conflicts = local_db.query(SyncConflict).filter(SyncConflict.status == "open").count()
            failed_total = local_db.query(SyncOutbox).filter(SyncOutbox.status == "failed").count()

            state.is_online = 1
            state.last_attempt_at = now
            if failed_total > 0 or open_conflicts > 0 or failed > 0:
                state.status = "SYNC_ERROR"
                state.last_error = last_error or (
                    f"{open_conflicts} conflict(s) require review."
                    if open_conflicts > 0
                    else "Some records failed to synchronize."
                )
            else:
                state.status = "ONLINE"
                state.last_successful_sync_at = now
                state.last_error = None
            state.updated_at = now
            local_db.add(state)
            local_db.commit()

            summary = get_sync_status_summary(local_db)
            message = (
                "Synchronization completed with conflicts requiring resolution."
                if open_conflicts > 0
                else "Synchronization failed for one or more records."
                if failed_total > 0
                else "Synchronization completed successfully."
            )
            return {
                "status": summary["status"],
                "pushed_count": pushed,
                "pulled_count": pulled,
                "failed_count": failed_total,
                "conflict_count": open_conflicts,
                "message": message,
                "sync_status": summary,
            }
    except Exception as exc:
        logger.exception("Unexpected synchronization error.")
        _cloud_schema_initialized = False
        try:
            with LocalSessionLocal() as db:
                reachable_now, _ = check_cloud_connectivity()
                state = _get_or_create_sync_state(db)
                state.is_online = 1 if reachable_now else 0
                state.status = "SYNC_ERROR" if reachable_now else "OFFLINE"
                state.last_attempt_at = _utcnow()
                state.last_error = str(exc)[:300]
                db.add(state)
                db.commit()
                summary = get_sync_status_summary(db)
        except Exception:
            summary = {
                "status": "SYNC_ERROR",
                "is_online": False,
                "cloud_configured": True,
                "cloud_target": "NeonDB Cloud",
                "local_storage": "SQLite Local",
                "pending_count": 0,
                "synced_count": 0,
                "failed_count": 1,
                "conflict_count": 0,
            }
        return {
            "status": summary["status"],
            "pushed_count": 0,
            "pulled_count": 0,
            "failed_count": summary["failed_count"],
            "conflict_count": summary["conflict_count"],
            "message": f"Sync error: {str(exc)[:200]}",
            "sync_status": summary,
        }
    finally:
        _sync_lock.release()


def resolve_sync_conflict(
    local_db: Session,
    conflict_id: int,
    strategy: str,
    resolution_note: str | None = None,
) -> SyncConflict:
    if settings.API_DATABASE_MODE == "postgres":
        raise RuntimeError(
            "Sync conflict resolution is unavailable when PostgreSQL is the API primary database."
        )

    conflict = local_db.query(SyncConflict).filter(SyncConflict.id == conflict_id).first()
    if conflict is None:
        raise ValueError("Conflict not found.")
    if conflict.status != "open":
        raise ValueError("This conflict has already been resolved.")

    reachable, _ = check_cloud_connectivity()
    if not reachable:
        raise RuntimeError("Internet connection is required to resolve conflicts with NeonDB.")

    entity_type = conflict.entity_type
    now = _utcnow()
    local_obj = _find_by_uuid_or_natural_key(
        local_db,
        entity_type,
        conflict.local_data or {"uuid": conflict.entity_uuid},
    )

    with CloudSessionLocal() as cloud_db:
        cloud_obj = _find_by_uuid_or_natural_key(
            cloud_db,
            entity_type,
            conflict.remote_data or {"uuid": conflict.entity_uuid},
        )
        if strategy == "keep_local":
            payload = _serialize_entity(entity_type, local_obj) if local_obj is not None else conflict.local_data
            saved_cloud = _apply_payload_to_target(cloud_db, entity_type, payload, existing_obj=cloud_obj)
            synced_hash = compute_entity_hash(entity_type, saved_cloud)
            if local_obj is not None:
                if hasattr(local_obj, "sync_status"):
                    local_obj.sync_status = "synced"
                if hasattr(local_obj, "last_synced_at"):
                    local_obj.last_synced_at = now
                if hasattr(local_obj, "last_synced_hash"):
                    local_obj.last_synced_hash = synced_hash
                local_db.add(local_obj)
            conflict.status = "resolved_local"
        elif strategy == "use_cloud":
            if (conflict.remote_data or {}).get("_deleted"):
                if local_obj is not None:
                    deleted_at_value = (conflict.remote_data or {}).get("deleted_at")
                    deleted_at = (
                        datetime.fromisoformat(deleted_at_value)
                        if deleted_at_value
                        else now
                    )
                    _soft_delete_local_object(
                        local_db,
                        entity_type,
                        local_obj,
                        deleted_at,
                    )
            else:
                if cloud_obj is None:
                    raise ValueError("Cloud record no longer exists in NeonDB.")
                remote_payload = _serialize_entity(entity_type, cloud_obj)
                synced_hash = compute_entity_hash(entity_type, cloud_obj)
                saved_local = _apply_payload_to_target(
                    local_db,
                    entity_type,
                    remote_payload,
                    existing_obj=local_obj,
                )
                if hasattr(saved_local, "sync_status"):
                    saved_local.sync_status = "synced"
                if hasattr(saved_local, "last_synced_at"):
                    saved_local.last_synced_at = now
                if hasattr(saved_local, "last_synced_hash"):
                    saved_local.last_synced_hash = synced_hash
                local_db.add(saved_local)
            conflict.status = "resolved_remote"
        else:
            raise ValueError("Unsupported resolution strategy.")
        cloud_db.commit()

    # Clear outbox conflict rows for this entity
    outbox_rows = (
        local_db.query(SyncOutbox)
        .filter(
            SyncOutbox.entity_type == entity_type,
            SyncOutbox.record_uuid == conflict.entity_uuid,
            SyncOutbox.status.in_(["conflict", "failed", "pending"]),
        )
        .all()
    )
    for row in outbox_rows:
        row.status = "synced"
        row.synced_at = now
        row.last_error = None
        local_db.add(row)

    conflict.resolution_note = resolution_note
    conflict.resolved_at = now
    local_db.add(conflict)

    state = _get_or_create_sync_state(local_db)
    remaining_conflicts = (
        local_db.query(SyncConflict)
        .filter(SyncConflict.status == "open", SyncConflict.id != conflict.id)
        .count()
    )
    remaining_failed = local_db.query(SyncOutbox).filter(SyncOutbox.status == "failed").count()
    if remaining_conflicts == 0 and remaining_failed == 0:
        state.status = "ONLINE"
        state.last_error = None
        state.last_successful_sync_at = now
        local_db.add(state)

    local_db.commit()
    local_db.refresh(conflict)
    return conflict


def trigger_background_sync_if_local(db: Session) -> None:
    """Trigger immediate asynchronous sync when a mutation committed to the local SQLite database."""
    if not _is_app_local_db(db):
        return
    # Run lightweight non-blocking thread so API latency stays low even if internet just dropped
    thread = threading.Thread(
        target=run_sync,
        kwargs={"force_pull": False},
        daemon=True,
        name="coffee-sync-push",
    )
    thread.start()


def initialize_local_and_sync() -> None:
    """Prepare SQLite local schema on startup and start non-blocking initial sync if online."""
    ensure_local_schema(local_engine)
    reachable, _ = check_cloud_connectivity()
    if reachable:
        with LocalSessionLocal() as db:
            state = _get_or_create_sync_state(db)
            state.status = "ONLINE"
            state.is_online = 1
            state.last_attempt_at = _utcnow()
            db.add(state)
            db.commit()
        thread = threading.Thread(
            target=run_sync,
            kwargs={"force_pull": True},
            daemon=True,
            name="coffee-sync-bootstrap",
        )
        thread.start()
    else:
        with LocalSessionLocal() as db:
            state = _get_or_create_sync_state(db)
            state.status = "OFFLINE"
            state.is_online = 0
            state.last_attempt_at = _utcnow()
            state.last_error = "Offline mode: using local SQLite database."
            db.add(state)
            db.commit()


def start_sync_worker() -> None:
    global _worker_thread
    if _worker_thread is not None and _worker_thread.is_alive():
        return
    _stop_event.clear()

    def _loop():
        while not _stop_event.wait(timeout=max(5, int(settings.SYNC_INTERVAL_SECONDS))):
            try:
                run_sync(force_pull=True)
            except Exception:
                logger.exception("Background sync loop failed.")

    _worker_thread = threading.Thread(target=_loop, daemon=True, name="coffee-sync-worker")
    _worker_thread.start()


def stop_sync_worker() -> None:
    _stop_event.set()
