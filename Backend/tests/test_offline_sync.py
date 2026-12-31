from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.routes import auth as auth_routes
from app.api.routes import category as category_routes
from app.api.routes import customer as customer_routes
from app.api.routes import discount as discount_routes
from app.api.routes import inventory as inventory_routes
from app.api.routes import menu as menu_routes
from app.api.routes import order as order_routes
from app.api.routes import payment as payment_routes
from app.api.routes import sync as sync_routes
from app.api.deps import get_current_user
from app.core.security import get_password_hash
from app.db.database import Base, get_db
from app.db.schema_sync import ensure_cloud_schema, ensure_local_schema
from app.models.category import Category
from app.models.customer import Customer
from app.models.discount import Discount
from app.models.inventory import Inventory, InventoryLog
from app.models.menu import Menu
from app.models.order import Order, OrderItem
from app.models.payment import Payment
from app.models.stock_control import MenuRecipeItem, OrderInventoryDeduction
from app.models.sync import SyncConflict, SyncOutbox, SyncTombstone
from app.models.user import User
from app.schemas.availability import MenuRecipeUpdate, RecipeItemInput
from app.schemas.category import CategoryCreate
from app.schemas.customer import CustomerCreate, CustomerUpdate
from app.schemas.discount import DiscountCreate
from app.schemas.inventory import InventoryCreate
from app.schemas.menu import MenuCreate, MenuUpdate
from app.schemas.order import OrderCreate, OrderItemCreate
from app.schemas.payment import PaymentCreate
from app.schemas.sync import SyncConflictResolveRequest, SyncConflictResponse
from app.services import sync_service


@pytest.fixture
def dual_sync_env(tmp_path, monkeypatch):
    local_path = tmp_path / "local_offline.db"
    cloud_path = tmp_path / "cloud_neon.db"
    local_url = f"sqlite:///{local_path.as_posix()}"
    cloud_url = f"sqlite:///{cloud_path.as_posix()}"

    local_eng = create_engine(local_url, connect_args={"check_same_thread": False})
    cloud_eng = create_engine(cloud_url, connect_args={"check_same_thread": False})
    LocalSess = sessionmaker(autocommit=False, autoflush=False, bind=local_eng)
    CloudSess = sessionmaker(autocommit=False, autoflush=False, bind=cloud_eng)

    ensure_local_schema(local_eng)
    ensure_cloud_schema(cloud_eng)

    # Seed initial cloud data (simulates NeonDB before going offline)
    with CloudSess() as cdb:
        admin_user = User(
            username="admin_sync",
            email="admin_sync@coffee.test",
            hashed_password=get_password_hash("password123"),
            role="admin",
            is_active=True,
        )
        cat = Category(name="Hot Coffee", description="Fresh espresso", icon="☕", status="Active")
        inv = Inventory(item_name="Arabica Beans", category="Coffee Beans", quantity=10.0, unit="kg", min_stock_level=2.0)
        cdb.add_all([admin_user, cat, inv])
        cdb.flush()
        espresso = Menu(code="ESP-01", category_id=cat.id, name="Espresso", price=2.50, status=True)
        cdb.add(espresso)
        cdb.flush()
        cdb.add(MenuRecipeItem(menu_id=espresso.id, inventory_id=inv.id, quantity_required=0.05))
        cdb.commit()

    is_online = {"value": True}

    def fake_connectivity():
        if is_online["value"]:
            return True, None
        return False, "Network disconnected"

    monkeypatch.setattr(sync_service, "local_engine", local_eng)
    monkeypatch.setattr(sync_service, "cloud_engine", cloud_eng)
    monkeypatch.setattr(sync_service, "LocalSessionLocal", LocalSess)
    monkeypatch.setattr(sync_service, "CloudSessionLocal", CloudSess)
    monkeypatch.setattr(sync_service, "check_cloud_connectivity", fake_connectivity)
    # Prevent async thread races in deterministic unit tests; trigger sync explicitly when desired
    monkeypatch.setattr(sync_service, "trigger_background_sync_if_local", lambda db: None)
    monkeypatch.setattr(sync_service, "_cloud_schema_initialized", False)

    yield {
        "local_url": local_url,
        "local_engine": local_eng,
        "cloud_engine": cloud_eng,
        "LocalSess": LocalSess,
        "CloudSess": CloudSess,
        "is_online": is_online,
    }

    local_eng.dispose()
    cloud_eng.dispose()


def test_full_offline_to_online_sync_and_deduplication(dual_sync_env):
    LocalSess = dual_sync_env["LocalSess"]
    CloudSess = dual_sync_env["CloudSess"]
    is_online = dual_sync_env["is_online"]

    # 1. Start application with internet access -> initial sync pulls users, categories, menus, recipes, inventory
    initial = sync_service.run_sync(force_pull=True)
    assert initial["status"] == "ONLINE"
    with LocalSess() as ldb:
        assert ldb.query(Menu).count() == 1
        assert ldb.query(User).count() == 1

    # 2. Disconnect internet -> automatic detection switches to OFFLINE
    is_online["value"] = False
    with LocalSess() as ldb:
        status_res = sync_routes.check_connection(db=ldb, current_user=SimpleNamespace(username="admin_sync"))
        assert status_res["status"] == "OFFLINE"
        assert status_res["is_online"] is False

    # Offline login works using locally cached credentials
    with LocalSess() as ldb:
        token_res = auth_routes.login(
            form_data=SimpleNamespace(username="admin_sync", password="password123"),
            db=ldb,
        )
        assert token_res["access_token"]
        admin_user = ldb.query(User).filter(User.username == "admin_sync").one()

    # 3-6. Create customer, discount, category, order, modify items, checkout & save offline
    with LocalSess() as ldb:
        espresso = ldb.query(Menu).filter(Menu.code == "ESP-01").one()
        customer = customer_routes.create_customer(
            CustomerCreate(name="Sok Dara", phone="012999888"),
            db=ldb,
            current_user=admin_user,
        )
        discount_routes.create_discount(
            DiscountCreate(
                name="Offline 10% Off",
                target_type="all_products",
                discount_value=10,
                discount_unit="percentage",
                start_date=date.today() - timedelta(days=1),
                end_date=date.today() + timedelta(days=5),
                is_active=True,
            ),
            db=ldb,
            current_user=admin_user,
        )
        offline_order = order_routes.create_order(
            OrderCreate(
                customer_id=customer.id,
                items=[OrderItemCreate(menu_id=espresso.id, quantity=2)],
            ),
            db=ldb,
            current_user=admin_user,
        )
        # Modify quantity offline (2 -> 3)
        offline_order = order_routes.modify_order_items(
            offline_order.id,
            menu_id=espresso.id,
            quantity=3,
            db=ldb,
            current_user=admin_user,
        )
        assert offline_order.total_amount == 6.75  # 3 * 2.50 = 7.50 - 10% = 6.75

        payment_routes.checkout_order(
            PaymentCreate(order_id=offline_order.id, amount_received=10.0, payment_currency="USD"),
            db=ldb,
            current_user=admin_user,
        )
        offline_order_number = offline_order.order_number
        summary = sync_service.get_sync_status_summary(ldb)
        assert summary["pending_count"] >= 4

    # 7-8. Close and reopen local SQLite engine while still offline -> verify data persists
    dual_sync_env["local_engine"].dispose()
    reopened_engine = create_engine(dual_sync_env["local_url"], connect_args={"check_same_thread": False})
    ReopenedSess = sessionmaker(autocommit=False, autoflush=False, bind=reopened_engine)
    dual_sync_env["local_engine"] = reopened_engine
    dual_sync_env["LocalSess"] = ReopenedSess
    sync_service.local_engine = reopened_engine
    sync_service.LocalSessionLocal = ReopenedSess

    with ReopenedSess() as ldb:
        persisted_order = ldb.query(Order).filter(Order.order_number == offline_order_number).one()
        assert persisted_order.status == "Paid"
        assert persisted_order.total_amount == 6.75
        inv = ldb.query(Inventory).filter(Inventory.item_name == "Arabica Beans").one()
        assert round(inv.quantity, 4) == 9.85  # 10.0 - 3 * 0.05

    # 9-11. Reconnect to internet, add a new cloud menu item, sync, and verify NO duplicates on repeat sync
    with CloudSess() as cdb:
        cat = cdb.query(Category).first()
        cdb.add(Menu(code="CLOUD-NEW", category_id=cat.id, name="Cloud Pour Over", price=4.5, status=True))
        cdb.commit()

    is_online["value"] = True
    first_sync = sync_service.run_sync(force_pull=True)
    assert first_sync["status"] == "ONLINE"
    assert first_sync["failed_count"] == 0
    assert first_sync["pushed_count"] >= 4
    assert first_sync["pulled_count"] >= 1

    # Run sync a second time -> idempotent, zero duplicates!
    second_sync = sync_service.run_sync(force_pull=True)
    assert second_sync["status"] == "ONLINE"
    assert second_sync["pushed_count"] == 0

    with CloudSess() as cdb:
        assert cdb.query(Order).filter(Order.order_number == offline_order_number).count() == 1
        assert cdb.query(Payment).count() == 1
        assert cdb.query(OrderInventoryDeduction).count() == 1
        assert cdb.query(InventoryLog).count() == 1
        cloud_inv = cdb.query(Inventory).filter(Inventory.item_name == "Arabica Beans").one()
        assert round(cloud_inv.quantity, 4) == 9.85

    with ReopenedSess() as ldb:
        assert ldb.query(Menu).filter(Menu.code == "CLOUD-NEW").count() == 1
        assert ldb.query(SyncOutbox).filter(SyncOutbox.status == "pending").count() == 0

    reopened_engine.dispose()


def test_sync_matches_menu_by_uuid_and_preserves_database_local_ids(
    dual_sync_env,
    monkeypatch,
):
    monkeypatch.setattr(sync_service.settings, "API_DATABASE_MODE", "local")
    local_uuid = "351bbfc4-abf4-4e90-bf00-3d8a2a3f9e4c"
    category_uuid = "1b2b9ee4-958d-4c65-83b3-751b0ff13f7a"

    with dual_sync_env["LocalSess"]() as local_db:
        category = Category(id=41, uuid=category_uuid, name="Test Category")
        menu = Menu(
            id=41,
            uuid=local_uuid,
            code="TEST-081",
            category_id=category.id,
            name="Test Menu Item 081",
            price=2.5,
            status=True,
        )
        local_db.add_all([category, menu])
        local_db.flush()
        queued = sync_service.queue_sync_change(local_db, "menu", menu)
        assert queued is not None, (
            sync_service.settings.API_DATABASE_MODE,
            sync_service._is_app_local_db(local_db),
        )
        local_db.flush()
        outbox = (
            local_db.query(SyncOutbox)
            .filter(SyncOutbox.entity_type == "menu", SyncOutbox.record_uuid == local_uuid)
            .one()
        )

        with dual_sync_env["CloudSess"]() as cloud_db:
            cloud_category = Category(
                id=81,
                uuid=category_uuid,
                name="Test Category",
            )
            cloud_menu = Menu(
                id=81,
                uuid=local_uuid,
                code="TEST-081",
                category_id=cloud_category.id,
                name="Test Menu Item 081",
                price=2.5,
                status=True,
            )
            cloud_db.add_all([cloud_category, cloud_menu])
            cloud_db.commit()

            assert sync_service._push_one_outbox_item(local_db, cloud_db, outbox) == "pushed"
            cloud_db.commit()
            local_db.commit()

            _, conflicts = sync_service._pull_cloud_updates(local_db, cloud_db)
            local_db.commit()

            assert conflicts == 0
            assert local_db.query(Menu).filter(Menu.uuid == local_uuid).count() == 1
            assert cloud_db.query(Menu).filter(Menu.uuid == local_uuid).count() == 1
            assert local_db.query(Menu).filter(Menu.uuid == local_uuid).one().id == 41
            assert cloud_db.query(Menu).filter(Menu.uuid == local_uuid).one().id == 81
            assert outbox.status == "synced"


def test_sync_conflicts_instead_of_replacing_uuid_on_natural_key_match(
    dual_sync_env,
    monkeypatch,
):
    monkeypatch.setattr(sync_service.settings, "API_DATABASE_MODE", "local")
    local_uuid = "351bbfc4-abf4-4e90-bf00-3d8a2a3f9e4c"
    cloud_uuid = "a9d4bd9d-fdd8-4cf3-b6bd-4dbb02f6b123"

    with dual_sync_env["LocalSess"]() as local_db:
        local_category = Category(
            uuid="1b2b9ee4-958d-4c65-83b3-751b0ff13f7a",
            name="Local Test Category",
        )
        local_db.add(local_category)
        local_db.flush()
        local_menu = Menu(
            uuid=local_uuid,
            code="TEST-CONFLICT",
            category_id=local_category.id,
            name="Local identity",
            price=2.5,
            status=True,
        )
        local_db.add(local_menu)
        local_db.flush()
        queued = sync_service.queue_sync_change(local_db, "menu", local_menu)
        assert queued is not None, (
            sync_service.settings.API_DATABASE_MODE,
            sync_service._is_app_local_db(local_db),
        )
        local_db.flush()
        outbox = (
            local_db.query(SyncOutbox)
            .filter(SyncOutbox.entity_type == "menu", SyncOutbox.record_uuid == local_uuid)
            .one()
        )

        with dual_sync_env["CloudSess"]() as cloud_db:
            cloud_category = Category(
                uuid="1b2b9ee4-958d-4c65-83b3-751b0ff13f7a",
                name="Cloud Test Category",
            )
            cloud_db.add(cloud_category)
            cloud_db.flush()
            cloud_menu = Menu(
                uuid=cloud_uuid,
                code="TEST-CONFLICT",
                category_id=cloud_category.id,
                name="Cloud identity",
                price=5.0,
                status=True,
            )
            cloud_db.add(cloud_menu)
            cloud_db.commit()

            assert sync_service._push_one_outbox_item(local_db, cloud_db, outbox) == "conflict"
            local_db.commit()

            saved_cloud = cloud_db.query(Menu).filter(Menu.id == cloud_menu.id).one()
            assert saved_cloud.uuid == cloud_uuid
            assert saved_cloud.name == "Cloud identity"
            assert local_db.query(Menu).filter(Menu.uuid == local_uuid).count() == 1
            assert local_db.query(SyncConflict).filter(
                SyncConflict.entity_type == "menu",
                SyncConflict.entity_uuid == local_uuid,
                SyncConflict.status == "open",
            ).count() == 1
            assert outbox.status == "conflict"

            _, pull_conflicts = sync_service._pull_cloud_updates(local_db, cloud_db)
            local_db.commit()
            assert pull_conflicts >= 1
            assert (
                local_db.query(Menu).filter(Menu.uuid == local_uuid).one().name
                == "Local identity"
            )


def test_serializing_existing_menu_without_uuid_fails_instead_of_inventing_identity():
    menu = Menu(
        uuid=None,
        code="LEGACY-NO-UUID",
        category_id=1,
        name="Legacy menu",
        price=2.5,
        status=True,
    )

    with pytest.raises(ValueError, match="without a UUID"):
        sync_service._serialize_entity("menu", menu)


def test_cloud_delete_tombstone_preserves_history_and_hides_customer(
    dual_sync_env,
    tmp_path,
):
    CloudSess = dual_sync_env["CloudSess"]
    LocalSess = dual_sync_env["LocalSess"]
    with CloudSess() as cloud_db:
        cloud_customer = Customer(
            name="Tombstone Customer",
            phone="555-0101",
            email="tombstone@example.test",
        )
        cloud_db.add(cloud_customer)
        cloud_db.commit()
        customer_uuid = cloud_customer.uuid

    sync_service.run_sync(force_pull=True)

    peer_engine = create_engine(
        f"sqlite:///{(tmp_path / 'peer.db').as_posix()}",
        connect_args={"check_same_thread": False},
    )
    ensure_local_schema(peer_engine)
    PeerSess = sessionmaker(autocommit=False, autoflush=False, bind=peer_engine)

    try:
        with PeerSess() as peer_db, CloudSess() as cloud_db:
            sync_service._pull_cloud_updates(peer_db, cloud_db)
            peer_db.commit()
            peer_customer = (
                peer_db.query(Customer)
                .filter(Customer.uuid == customer_uuid)
                .one()
            )
            historical_order = Order(
                order_number="HISTORICAL-CUSTOMER-1",
                customer_id=peer_customer.id,
                status="Paid",
            )
            peer_db.add(historical_order)
            peer_db.commit()
            historical_order_id = historical_order.id

        with LocalSess() as local_db:
            local_customer = (
                local_db.query(Customer)
                .filter(Customer.uuid == customer_uuid)
                .one()
            )
            customer_routes.crud_customer.delete_customer(local_db, local_customer)

        sync_service.run_sync(force_pull=True)

        with CloudSess() as cloud_db:
            tombstone = (
                cloud_db.query(SyncTombstone)
                .filter(
                    SyncTombstone.entity_type == "customer",
                    SyncTombstone.record_uuid == customer_uuid,
                )
                .one()
            )
            assert tombstone is not None

        with PeerSess() as peer_db, CloudSess() as cloud_db:
            pulled, conflicts = sync_service._pull_cloud_updates(
                peer_db,
                cloud_db,
            )
            peer_db.commit()
            peer_customer = (
                peer_db.query(Customer)
                .filter(Customer.uuid == customer_uuid)
                .one()
            )
            assert peer_customer.sync_status == "deleted"
            assert peer_db.get(Order, historical_order_id).customer_id == peer_customer.id
            assert customer_routes.crud_customer.get_customers(peer_db) == []
            assert pulled >= 1
            assert conflicts == 0
            with pytest.raises(ValueError, match="Customer is unavailable"):
                order_routes.crud_order.create_order(
                    peer_db,
                    OrderCreate(
                        customer_id=peer_customer.id,
                        items=[
                            OrderItemCreate(
                                menu_id=peer_db.query(Menu).first().id,
                                quantity=1,
                            )
                        ],
                    ),
                )
    finally:
        peer_engine.dispose()


def test_cloud_delete_conflicts_with_pending_local_change(
    dual_sync_env,
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(
        customer_routes.crud_customer,
        "trigger_background_sync_if_local",
        lambda db: None,
    )
    CloudSess = dual_sync_env["CloudSess"]
    LocalSess = dual_sync_env["LocalSess"]
    with CloudSess() as cloud_db:
        cloud_customer = Customer(
            name="Conflict Customer",
            phone="555-0102",
            email="conflict@example.test",
        )
        cloud_db.add(cloud_customer)
        cloud_db.commit()
        customer_uuid = cloud_customer.uuid

    sync_service.run_sync(force_pull=True)

    peer_engine = create_engine(
        f"sqlite:///{(tmp_path / 'conflict-peer.db').as_posix()}",
        connect_args={"check_same_thread": False},
    )
    ensure_local_schema(peer_engine)
    PeerSess = sessionmaker(autocommit=False, autoflush=False, bind=peer_engine)

    try:
        with PeerSess() as peer_db, CloudSess() as cloud_db:
            sync_service._pull_cloud_updates(peer_db, cloud_db)
            peer_db.commit()
            peer_customer = (
                peer_db.query(Customer)
                .filter(Customer.uuid == customer_uuid)
                .one()
            )
            peer_customer.name = "Unsynced local name"
            queued = sync_service.queue_sync_change(peer_db, "customer", peer_customer)
            assert queued is not None
            peer_db.commit()

        with LocalSess() as local_db:
            local_customer = (
                local_db.query(Customer)
                .filter(Customer.uuid == customer_uuid)
                .one()
            )
            customer_routes.crud_customer.delete_customer(local_db, local_customer)
            assert local_db.query(SyncOutbox).filter(
                SyncOutbox.entity_type == "customer",
                SyncOutbox.record_uuid == customer_uuid,
                SyncOutbox.operation == "delete",
            ).count() == 1
        sync_result = sync_service.run_sync(force_pull=True)
        assert sync_result["pushed_count"] >= 1, sync_result
        with CloudSess() as cloud_db:
            assert cloud_db.query(Customer).filter(Customer.uuid == customer_uuid).count() == 0
            assert cloud_db.query(SyncTombstone).filter(
                SyncTombstone.entity_type == "customer",
                SyncTombstone.record_uuid == customer_uuid,
            ).count() == 1

        with PeerSess() as peer_db, CloudSess() as cloud_db:
            _pulled, conflicts = sync_service._pull_cloud_updates(peer_db, cloud_db)
            peer_db.commit()
            peer_customer = (
                peer_db.query(Customer)
                .filter(Customer.uuid == customer_uuid)
                .one()
            )
            conflict = (
                peer_db.query(SyncConflict)
                .filter(
                    SyncConflict.entity_type == "customer",
                    SyncConflict.entity_uuid == customer_uuid,
                    SyncConflict.status == "open",
                )
                .one()
            )
            assert conflicts == 1
            assert peer_customer.name == "Unsynced local name"
            assert peer_customer.sync_status == "conflict"
            assert conflict.remote_data["_deleted"] is True
            resolved = sync_service.resolve_sync_conflict(
                peer_db,
                conflict.id,
                strategy="use_cloud",
            )
            assert resolved.status == "resolved_remote"
            assert peer_customer.sync_status == "deleted"
    finally:
        peer_engine.dispose()


def test_conflict_detection_and_resolution_preserves_data(dual_sync_env):
    LocalSess = dual_sync_env["LocalSess"]
    CloudSess = dual_sync_env["CloudSess"]
    is_online = dual_sync_env["is_online"]

    # Initial sync so both DBs share baseline last_synced_hash
    assert sync_service.run_sync(force_pull=True)["status"] == "ONLINE"

    # Disconnect and edit Espresso price locally
    is_online["value"] = False
    with LocalSess() as ldb:
        admin_user = ldb.query(User).filter(User.username == "admin_sync").one()
        espresso = ldb.query(Menu).filter(Menu.code == "ESP-01").one()
        menu_routes.update_menu(
            espresso.id,
            MenuUpdate(price=3.00),
            db=ldb,
            current_user=admin_user,
        )

    # Simultaneously update Espresso price in NeonDB cloud
    with CloudSess() as cdb:
        cloud_espresso = cdb.query(Menu).filter(Menu.code == "ESP-01").one()
        cloud_espresso.price = 3.75
        cdb.add(cloud_espresso)
        cdb.commit()

    # Reconnect and sync -> conflict MUST be detected without silently overwriting either side!
    is_online["value"] = True
    sync_res = sync_service.run_sync(force_pull=True)
    assert sync_res["status"] == "SYNC_ERROR"
    assert sync_res["conflict_count"] == 1

    with LocalSess() as ldb:
        assert ldb.query(Menu).filter(Menu.code == "ESP-01").one().price == 3.00
        conflict = ldb.query(SyncConflict).filter(SyncConflict.status == "open").one()
        assert conflict.local_data["price"] == 3.0
        assert conflict.remote_data["price"] == 3.75

    with CloudSess() as cdb:
        assert cdb.query(Menu).filter(Menu.code == "ESP-01").one().price == 3.75

    # Resolve conflict by choosing Cloud value ("use_cloud")
    with LocalSess() as ldb:
        conflict = ldb.query(SyncConflict).filter(SyncConflict.status == "open").one()
        resolved = sync_routes.resolve_conflict(
            conflict.id,
            SyncConflictResolveRequest(strategy="use_cloud", resolution_note="Use updated cloud menu price"),
            db=ldb,
            current_user=SimpleNamespace(role="manager"),
        )
        assert resolved.status == "resolved_remote"
        assert ldb.query(Menu).filter(Menu.code == "ESP-01").one().price == 3.75
        assert sync_service.get_sync_status_summary(ldb)["status"] == "ONLINE"


def test_sync_conflicts_require_manager_and_redact_password_hashes():
    app = FastAPI()
    app.include_router(sync_routes.router)
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(role="cashier")
    app.dependency_overrides[get_db] = lambda: None

    with TestClient(app) as client:
        response = client.get("/conflicts")

    assert response.status_code == 403

    conflict = SyncConflictResponse(
        id=1,
        uuid="conflict-uuid",
        entity_type="user",
        entity_uuid="user-uuid",
        display_name="admin",
        local_data={
            "username": "admin",
            "hashed_password": "local-secret-hash",
            "metadata": [{"password_hash": "nested-secret-hash"}],
        },
        remote_data={"hashed_password": "remote-secret-hash"},
        status="open",
        created_at=datetime.now(timezone.utc),
    )
    assert conflict.local_data["username"] == "admin"
    assert conflict.local_data["hashed_password"] == "[REDACTED]"
    assert conflict.local_data["metadata"][0]["password_hash"] == "[REDACTED]"
    assert conflict.remote_data["hashed_password"] == "[REDACTED]"
