from datetime import datetime, timezone
import uuid

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from app.db.database import Base
from app.models.sync import SyncTombstone

# Ensure all models are registered before metadata creation
import app.models  # noqa: F401


SYNCED_TABLES_WITH_ID = (
    "users",
    "categories",
    "menu",
    "menu_recipe_items",
    "inventory",
    "inventory_logs",
    "customers",
    "tables",
    "rooms",
    "bookings",
    "buildings",
    "floors",
    "sofa_areas",
    "discounts",
    "orders",
    "order_items",
    "order_inventory_deductions",
    "payments",
    "expenses",
)

TABLES_WITH_UPDATED_AT = (
    "users",
    "categories",
    "menu",
    "menu_recipe_items",
    "inventory",
    "customers",
    "tables",
    "rooms",
    "bookings",
    "buildings",
    "floors",
    "sofa_areas",
    "discounts",
    "orders",
    "order_items",
    "order_inventory_deductions",
    "payments",
    "expenses",
)

TABLES_WITH_HASH = (
    "users",
    "categories",
    "menu",
    "menu_recipe_items",
    "inventory",
    "customers",
    "tables",
    "rooms",
    "bookings",
    "buildings",
    "floors",
    "sofa_areas",
    "discounts",
    "orders",
    "expenses",
    "system_settings",
)


def _ensure_sync_columns(target_engine: Engine, include_sync_tables: bool) -> None:
    dialect = target_engine.dialect.name
    insp = inspect(target_engine)
    existing_tables = set(insp.get_table_names())
    expected_business = {
        name for name in Base.metadata.tables if not name.startswith("sync_")
    }
    expected_all = set(Base.metadata.tables)
    needed_tables = expected_all if include_sync_tables else expected_business

    if not needed_tables.issubset(existing_tables):
        if include_sync_tables:
            Base.metadata.create_all(bind=target_engine)
        else:
            business_tables = [
                table
                for name, table in Base.metadata.tables.items()
                if not name.startswith("sync_")
            ]
            Base.metadata.create_all(bind=target_engine, tables=business_tables)
        insp = inspect(target_engine)
        existing_tables = set(insp.get_table_names())

    now_iso = datetime.now(timezone.utc).isoformat()

    with target_engine.begin() as conn:
        cols_by_table: dict[str, set[str]] = {}
        indexes_by_table: dict[str, set[str]] = {}

        if dialect == "postgresql":
            col_rows = conn.execute(
                text(
                    "SELECT table_name, column_name FROM information_schema.columns "
                    "WHERE table_schema = current_schema()"
                )
            ).fetchall()
            for t_name, c_name in col_rows:
                cols_by_table.setdefault(t_name, set()).add(c_name)
            idx_rows = conn.execute(
                text(
                    "SELECT tablename, indexname FROM pg_indexes "
                    "WHERE schemaname = current_schema()"
                )
            ).fetchall()
            for t_name, idx_name in idx_rows:
                indexes_by_table.setdefault(t_name, set()).add(idx_name)
        else:
            for t_name in existing_tables:
                cols_by_table[t_name] = {c["name"] for c in insp.get_columns(t_name)}
                indexes_by_table[t_name] = {idx["name"] for idx in insp.get_indexes(t_name)}

        for table_name in SYNCED_TABLES_WITH_ID:
            if table_name not in existing_tables:
                continue
            cols = cols_by_table.get(table_name, set())
            indexes = indexes_by_table.get(table_name, set())

            if "uuid" not in cols:
                conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN uuid VARCHAR(36)"))
            rows = conn.execute(text(f"SELECT id FROM {table_name} WHERE uuid IS NULL")).fetchall()
            for (row_id,) in rows:
                conn.execute(
                    text(f"UPDATE {table_name} SET uuid = :u WHERE id = :id"),
                    {"u": str(uuid.uuid4()), "id": row_id},
                )

            idx_name = f"ix_{table_name}_uuid"
            if idx_name not in indexes:
                conn.execute(text(f"CREATE UNIQUE INDEX IF NOT EXISTS {idx_name} ON {table_name} (uuid)"))

            if "sync_status" not in cols:
                conn.execute(
                    text(
                        f"ALTER TABLE {table_name} ADD COLUMN sync_status VARCHAR(20) NOT NULL DEFAULT 'synced'"
                    )
                )
            if "last_synced_at" not in cols:
                col_type = "TIMESTAMP WITH TIME ZONE" if dialect == "postgresql" else "DATETIME"
                conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN last_synced_at {col_type}"))

        for table_name in TABLES_WITH_UPDATED_AT:
            if table_name not in existing_tables:
                continue
            cols = cols_by_table.get(table_name, set())
            if "updated_at" not in cols:
                if dialect == "postgresql":
                    conn.execute(
                        text(
                            f"ALTER TABLE {table_name} ADD COLUMN updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()"
                        )
                    )
                else:
                    conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN updated_at DATETIME"))
                    conn.execute(
                        text(f"UPDATE {table_name} SET updated_at = :ts WHERE updated_at IS NULL"),
                        {"ts": now_iso},
                    )

        if "system_settings" in existing_tables:
            cols = cols_by_table.get("system_settings", set())
            if "sync_status" not in cols:
                conn.execute(
                    text(
                        "ALTER TABLE system_settings ADD COLUMN sync_status VARCHAR(20) NOT NULL DEFAULT 'synced'"
                    )
                )
            if "last_synced_at" not in cols:
                col_type = "TIMESTAMP WITH TIME ZONE" if dialect == "postgresql" else "DATETIME"
                conn.execute(text(f"ALTER TABLE system_settings ADD COLUMN last_synced_at {col_type}"))

        for table_name in TABLES_WITH_HASH:
            if table_name not in existing_tables:
                continue
            cols = cols_by_table.get(table_name, set())
            if "last_synced_hash" not in cols:
                conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN last_synced_hash VARCHAR(64)"))


def ensure_local_schema(local_engine: Engine) -> None:
    _ensure_sync_columns(local_engine, include_sync_tables=True)


def ensure_cloud_schema(cloud_engine: Engine) -> None:
    _ensure_sync_columns(cloud_engine, include_sync_tables=False)
    SyncTombstone.__table__.create(bind=cloud_engine, checkfirst=True)
