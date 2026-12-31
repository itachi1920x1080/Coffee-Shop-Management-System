from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import settings
from app.api.routes import (
    ai,
    booking,
    debug as debug_route,
    expense,
    face_auth,
    inventory,
    menu as menu_route,
    poster_route,
    recommendation_route,
    report,
    table,
    upload,
)
from app.db.database import get_db


def _client(current_user=None, db=None):
    app = FastAPI()
    app.include_router(poster_route.router, prefix="/ai-poster")
    app.include_router(upload.router, prefix="/uploads")
    app.include_router(ai.router, prefix="/ai")
    app.include_router(menu_route.router, prefix="/menus")
    app.include_router(recommendation_route.router, prefix="/ai")
    app.include_router(face_auth.router, prefix="/face-auth")
    app.include_router(expense.router, prefix="/expenses")
    app.include_router(inventory.router, prefix="/inventory")
    app.include_router(report.router, prefix="/reports")
    app.include_router(table.router, prefix="/tables")
    app.include_router(booking.router, prefix="/workspace")
    app.include_router(debug_route.router, prefix="/debug")
    app.dependency_overrides[get_db] = lambda: db if db is not None else Mock()
    if current_user is not None:
        app.dependency_overrides[get_current_user] = lambda: current_user
    return TestClient(app)


def test_sensitive_routes_require_authentication():
    client = _client()
    requests = [
        ("post", "/ai-poster/generate-poster/1", {"json": {}}),
        ("get", "/ai-poster/posters/1", {}),
        ("get", "/ai-poster/posters/1/download", {}),
        ("delete", "/ai-poster/posters/1", {}),
        ("post", "/ai/generate-menu", {"json": {"category": "Tea"}}),
        (
            "post",
            "/ai/generate-description",
            {"json": {"name": "Tea", "type": "menu"}},
        ),
        ("get", "/ai/recommendations/1", {}),
        ("get", "/ai/popular", {}),
        ("post", "/ai/track", {"json": {"menu_id": 1, "action": "click"}}),
        ("get", "/ai/analytics", {}),
        (
            "post",
            "/face-auth/register/1",
            {"files": {"file": ("face.png", b"image", "image/png")}},
        ),
    ]

    for method, path, kwargs in requests:
        response = getattr(client, method)(path, **kwargs)
        assert response.status_code == 401, (method, path, response.text)


def test_cashier_cannot_generate_ai_or_register_faces():
    cashier = SimpleNamespace(role="cashier")
    client = _client(current_user=cashier)

    ai_response = client.post("/ai/generate-menu", json={"category": "Tea"})
    poster_response = client.post(
        "/ai-poster/generate-poster/1",
        json={},
    )
    delete_response = client.delete("/ai-poster/posters/1")
    face_response = client.post(
        "/face-auth/register/1",
        files={"file": ("face.png", b"image", "image/png")},
    )

    assert ai_response.status_code == 403
    assert poster_response.status_code == 403
    assert delete_response.status_code == 403
    assert face_response.status_code == 403


def test_cashier_cannot_read_internal_menu_recipe():
    client = _client(current_user=SimpleNamespace(role="cashier"))

    response = client.get("/menus/1/recipe")

    assert response.status_code == 403


def test_menu_can_be_retrieved_by_global_uuid_without_changing_local_id(monkeypatch):
    menu_uuid = "351bbfc4-abf4-4e90-bf00-3d8a2a3f9e4c"
    menu = SimpleNamespace(id=81, uuid=menu_uuid)
    monkeypatch.setattr(menu_route.crud_menu, "get_menu_by_uuid", lambda db, menu_uuid: menu)
    monkeypatch.setattr(
        menu_route,
        "serialize_menu",
        lambda db, menu, include_internal_stock_details: {
            "id": menu.id,
            "uuid": menu.uuid,
            "code": "TEST-081",
            "category_id": 1,
            "name": "Test Menu Item 081",
            "price": 2.5,
            "status": True,
        },
    )

    response = _client(db=Mock()).get(f"/menus/by-uuid/{menu_uuid}")

    assert response.status_code == 200
    assert response.json()["id"] == 81
    assert response.json()["uuid"] == menu_uuid
    assert response.json()["code"] == "TEST-081"


def test_menu_database_diagnostic_is_admin_only_and_returns_target_rows():
    unauthenticated = _client()
    assert unauthenticated.get("/debug/menu-records").status_code == 401

    cashier = _client(current_user=SimpleNamespace(role="cashier"))
    assert cashier.get("/debug/menu-records").status_code == 403

    db = Mock()
    db.execute.return_value.mappings.return_value.all.return_value = [
        {
            "id": 41,
            "uuid": "a9d4bd9d-example",
            "code": "TEST-041",
            "category_id": 1,
            "sync_status": "synced",
            "updated_at": "2026-12-31T00:00:00Z",
        }
    ]
    admin = _client(current_user=SimpleNamespace(role="admin"), db=db)

    response = admin.get("/debug/menu-records")

    assert response.status_code == 200
    assert response.json()["records"][0]["id"] == 41
    assert db.execute.call_args.args[1] == {
        "local_id": 41,
        "cloud_id": 81,
        "target_uuid": "351bbfc4-abf4-4e90-bf00-3d8a2a3f9e4c",
    }


def test_database_identity_diagnostic_is_admin_only():
    unauthenticated = _client()
    assert unauthenticated.get("/debug/database-identity").status_code == 401

    cashier = _client(current_user=SimpleNamespace(role="cashier"))
    assert cashier.get("/debug/database-identity").status_code == 403

    identity = {
        "database_name": "neondb",
        "database_user": "app_user",
        "schema_name": "public",
        "search_path": "public",
        "application_name": "api",
        "database_version": "PostgreSQL test version",
    }
    db = Mock()
    db.get_bind.return_value.dialect.name = "postgresql"
    db.execute.return_value.mappings.return_value.first.return_value = identity
    admin = _client(current_user=SimpleNamespace(role="admin"), db=db)

    response = admin.get("/debug/database-identity")

    assert response.status_code == 200
    assert response.json() == {
        "api_database_mode": settings.API_DATABASE_MODE,
        "dialect": "postgresql",
        "database": identity,
    }


def test_database_identity_diagnostic_supports_sqlite():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
    )
    with Session(engine) as db:
        admin = _client(current_user=SimpleNamespace(role="admin"), db=db)

        response = admin.get("/debug/database-identity")

    engine.dispose()
    assert response.status_code == 200
    assert response.json()["dialect"] == "sqlite"
    assert response.json()["database"]["database_name"] == "SQLite"
    assert response.json()["database"]["database_version"]


def test_database_identity_diagnostic_rejects_unsupported_dialect():
    db = Mock()
    db.get_bind.return_value.dialect.name = "mysql"
    admin = _client(current_user=SimpleNamespace(role="admin"), db=db)

    response = admin.get("/debug/database-identity")

    assert response.status_code == 501


def test_cashier_cannot_access_financial_or_manual_stock_operations():
    client = _client(current_user=SimpleNamespace(role="cashier"))
    requests = [
        ("get", "/expenses/", {}),
        ("get", "/expenses/1", {}),
        ("post", "/expenses/", {"json": {"title": "Supplies", "amount": 10, "category": "Other"}}),
        ("put", "/expenses/1", {"json": {"amount": 12}}),
        ("delete", "/expenses/1", {}),
        (
            "get",
            "/reports/summary?start_date=2025-01-01&end_date=2025-01-31",
            {},
        ),
        (
            "get",
            "/reports/export/csv?start_date=2025-01-01&end_date=2025-01-31",
            {},
        ),
        (
            "get",
            "/reports/export/pdf?start_date=2025-01-01&end_date=2025-01-31",
            {},
        ),
        (
            "put",
            "/inventory/1/stock",
            {"json": {"amount": 1, "action": "add"}},
        ),
        ("post", "/tables/", {"json": {"number": "T01", "capacity": 4}}),
        ("put", "/tables/1", {"json": {"capacity": 5}}),
        ("delete", "/tables/1", {}),
        (
            "post",
            "/workspace/rooms",
            {"json": {"name": "Room A", "capacity": 4, "price_per_hour": 10}},
        ),
        ("put", "/workspace/rooms/1", {"json": {"capacity": 5}}),
        ("delete", "/workspace/rooms/1", {}),
        ("post", "/workspace/sofas", {"json": {"name": "Sofa A"}}),
        ("put", "/workspace/sofas/1", {"json": {"capacity": 5}}),
        ("delete", "/workspace/sofas/1", {}),
    ]

    for method, path, kwargs in requests:
        response = getattr(client, method)(path, **kwargs)
        assert response.status_code == 403, (method, path, response.text)


def test_manager_can_generate_poster_as_the_authenticated_user(monkeypatch):
    manager = SimpleNamespace(role="manager", id=9)
    client = _client(current_user=manager)
    generation_args = {}

    def generate_poster(**kwargs):
        generation_args.update(kwargs)
        return {
            "id": 1,
            "menu_id": 2,
            "product_name": "Latte",
            "poster_path": "/uploads/posters/latte.png",
            "poster_url": "/uploads/posters/latte.png",
            "status": "generated",
        }

    monkeypatch.setattr(
        poster_route.PosterService,
        "generate_and_save_poster",
        generate_poster,
    )

    response = client.post("/ai-poster/generate-poster/2", json={})

    assert response.status_code == 200
    assert generation_args["user_id"] == 9


def test_poster_file_path_cannot_escape_poster_directory():
    with pytest.raises(HTTPException) as error:
        poster_route._get_poster_file_path("../../README.md")

    assert error.value.status_code == 404


def test_authenticated_user_can_read_upload_and_path_traversal_is_rejected(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(upload, "UPLOADS_DIRECTORY", tmp_path)
    (tmp_path / "menu.webp").write_bytes(b"image")
    client = _client(current_user=SimpleNamespace(role="cashier"))

    response = client.get("/uploads/menu.webp")
    traversal_response = client.get("/uploads/%2E%2E%2FREADME.md")

    assert response.status_code == 200
    assert response.content == b"image"
    assert traversal_response.status_code == 404


def test_authenticated_user_can_download_poster(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(poster_route.PosterService, "POSTER_DIR", str(tmp_path))
    poster_file = tmp_path / "latte.png"
    poster_file.write_bytes(b"poster")
    db = Mock()
    db.query.return_value.filter.return_value.first.return_value = SimpleNamespace(
        id=1,
        poster_path=str(poster_file),
    )
    client = _client(current_user=SimpleNamespace(role="cashier"), db=db)

    response = client.get("/ai-poster/posters/1/download")

    assert response.status_code == 200
    assert response.content == b"poster"


def test_popular_route_remains_reachable_with_authentication(monkeypatch):
    manager = SimpleNamespace(role="manager")
    client = _client(current_user=manager)
    monkeypatch.setattr(
        recommendation_route.RecommendationService,
        "get_popular_items",
        lambda db, limit: [],
    )

    response = client.get("/ai/popular")

    assert response.status_code == 200
    assert response.json() == {"items": []}


def test_recommendation_action_rejects_unknown_values():
    client = _client(current_user=SimpleNamespace(role="cashier"))

    response = client.post("/ai/track", json={"menu_id": 1, "action": "delete"})

    assert response.status_code == 422
