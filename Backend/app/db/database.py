from contextlib import contextmanager
from urllib.parse import urlparse

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import declarative_base, sessionmaker

from app.core.config import settings


SQLITE_BUSY_TIMEOUT_SECONDS = 30


def _configure_sqlite_connection(dbapi_connection, _connection_record):
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute(f"PRAGMA busy_timeout={SQLITE_BUSY_TIMEOUT_SECONDS * 1000}")
    finally:
        cursor.close()


def _enable_sqlite_wal(engine) -> None:
    with engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA journal_mode=WAL")


def _create_cloud_engine(database_url: str):
    parsed = urlparse(database_url)
    kwargs = {"pool_pre_ping": True}
    if parsed.scheme.startswith("sqlite"):
        kwargs["connect_args"] = {
            "check_same_thread": False,
            "timeout": SQLITE_BUSY_TIMEOUT_SECONDS,
        }
    elif parsed.scheme.startswith("postgresql"):
        kwargs["connect_args"] = {
            "connect_timeout": max(1, int(settings.CLOUD_HEALTH_TIMEOUT_SECONDS))
        }
    eng = create_engine(database_url, **kwargs)
    if parsed.scheme.startswith("sqlite"):
        event.listen(eng, "connect", _configure_sqlite_connection)
        _enable_sqlite_wal(eng)
    return eng


def _create_local_engine(local_url: str):
    parsed = urlparse(local_url)
    kwargs = {"pool_pre_ping": True}
    if parsed.scheme.startswith("sqlite"):
        kwargs["connect_args"] = {
            "check_same_thread": False,
            "timeout": SQLITE_BUSY_TIMEOUT_SECONDS,
        }
    eng = create_engine(local_url, **kwargs)
    if parsed.scheme.startswith("sqlite"):
        event.listen(eng, "connect", _configure_sqlite_connection)
        _enable_sqlite_wal(eng)
    return eng


# Cloud engine (NeonDB PostgreSQL when configured via DATABASE_URL)
cloud_engine = _create_cloud_engine(settings.DATABASE_URL)
CloudSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=cloud_engine)

# Local SQLite engine (primary offline-first store for POS & operational data)
local_engine = _create_local_engine(settings.LOCAL_DATABASE_URL)
LocalSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=local_engine)

# Preserve `engine` / `SessionLocal` names for existing seed scripts targeting NeonDB.
engine = cloud_engine
SessionLocal = CloudSessionLocal

Base = declarative_base()


def get_api_engine():
    """Return the configured primary engine for API requests."""
    if settings.API_DATABASE_MODE == "postgres":
        if cloud_engine.dialect.name != "postgresql":
            raise RuntimeError(
                "API_DATABASE_MODE=postgres requires DATABASE_URL to use PostgreSQL."
            )
        return cloud_engine
    return local_engine


def get_db():
    """Yield a session for the selected API primary database."""
    session_factory = (
        CloudSessionLocal
        if settings.API_DATABASE_MODE == "postgres"
        else LocalSessionLocal
    )
    db = session_factory()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def cloud_session_scope():
    """Provide a transactional session against the cloud NeonDB database."""
    session = CloudSessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@contextmanager
def local_session_scope():
    """Provide a transactional session against the local SQLite database."""
    session = LocalSessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def check_cloud_connectivity() -> tuple[bool, str | None]:
    """Return (is_reachable, error_message) for the configured cloud NeonDB engine."""
    try:
        with cloud_engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True, None
    except Exception as exc:
        return False, str(exc)
