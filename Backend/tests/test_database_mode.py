import asyncio
from unittest.mock import MagicMock, Mock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db import database
from app.models.customer import Customer
from app.services import sync_service


def test_get_db_uses_local_session_factory_by_default(monkeypatch):
    session = Mock()
    monkeypatch.setattr(settings, "API_DATABASE_MODE", "local")
    monkeypatch.setattr(database, "LocalSessionLocal", lambda: session)

    generator = database.get_db()

    assert next(generator) is session
    with pytest.raises(StopIteration):
        next(generator)
    session.close.assert_called_once()


def test_get_db_selects_postgres_session_factory_in_hosted_mode(monkeypatch):
    session = Mock()
    monkeypatch.setattr(settings, "API_DATABASE_MODE", "postgres")
    monkeypatch.setattr(database, "CloudSessionLocal", lambda: session)

    generator = database.get_db()

    assert next(generator) is session
    with pytest.raises(StopIteration):
        next(generator)
    session.close.assert_called_once()


def test_postgres_mode_rejects_non_postgresql_database_url(monkeypatch):
    sqlite_engine = create_engine("sqlite://")
    monkeypatch.setattr(settings, "API_DATABASE_MODE", "postgres")
    monkeypatch.setattr(database, "cloud_engine", sqlite_engine)

    try:
        with pytest.raises(RuntimeError, match="requires DATABASE_URL to use PostgreSQL"):
            database.get_api_engine()
    finally:
        sqlite_engine.dispose()


def test_sync_is_disabled_in_postgres_primary_mode(monkeypatch):
    monkeypatch.setattr(settings, "API_DATABASE_MODE", "postgres")
    monkeypatch.setattr(sync_service, "check_cloud_connectivity", lambda: (True, None))

    result = sync_service.run_sync(force_pull=True)

    assert result["status"] == "ONLINE"
    assert result["pushed_count"] == 0
    assert result["pulled_count"] == 0
    assert "synchronization is disabled" in result["message"]


def test_postgres_primary_does_not_queue_replication_events(monkeypatch):
    engine = create_engine("sqlite://")
    monkeypatch.setattr(settings, "API_DATABASE_MODE", "postgres")

    try:
        with Session(engine) as db:
            result = sync_service.queue_sync_change(
                db,
                "customer",
                Customer(name="New customer", phone="555-0199"),
            )

        assert result is None
    finally:
        engine.dispose()


def test_postgres_primary_sync_status_describes_database_mode(monkeypatch):
    monkeypatch.setattr(settings, "API_DATABASE_MODE", "postgres")

    summary = sync_service.get_sync_status_summary(Mock())

    assert summary["status"] == "ONLINE"
    assert summary["cloud_target"] == "PostgreSQL Primary"
    assert summary["local_storage"] == "PostgreSQL Primary"
    assert summary["pending_count"] == 0


def test_postgres_primary_startup_skips_local_sync_worker(monkeypatch):
    from main import app, lifespan

    engine = MagicMock()
    monkeypatch.setattr(settings, "API_DATABASE_MODE", "postgres")
    monkeypatch.setattr("main.get_api_engine", lambda: engine)
    initialize_local = Mock()
    start_worker = Mock()
    stop_worker = Mock()
    monkeypatch.setattr("main.initialize_local_and_sync", initialize_local)
    monkeypatch.setattr("main.start_sync_worker", start_worker)
    monkeypatch.setattr("main.stop_sync_worker", stop_worker)

    async def run_lifespan():
        async with lifespan(app):
            pass

    asyncio.run(run_lifespan())

    engine.connect.return_value.__enter__.return_value.execute.assert_called_once()
    initialize_local.assert_not_called()
    start_worker.assert_not_called()
    stop_worker.assert_not_called()
