from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import get_current_admin
from app.core.config import settings
from app.db.database import get_db
from app.models.user import User

router = APIRouter()


@router.get("/menu-records")
def read_debug_menu_records(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin),
):
    rows = db.execute(
        text(
            """
            SELECT id, uuid, code, category_id, sync_status, updated_at
            FROM menu
            WHERE id IN (:local_id, :cloud_id)
               OR uuid = :target_uuid
            ORDER BY id
            """
        ),
        {
            "local_id": 41,
            "cloud_id": 81,
            "target_uuid": "351bbfc4-abf4-4e90-bf00-3d8a2a3f9e4c",
        },
    ).mappings().all()
    return {"records": [dict(row) for row in rows]}


@router.get("/database-identity")
def read_debug_database_identity(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin),
):
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        query = text(
            """
            SELECT
                current_database() AS database_name,
                current_user AS database_user,
                current_schema() AS schema_name,
                current_setting('search_path') AS search_path,
                current_setting('application_name') AS application_name,
                version() AS database_version
            """
        )
    elif dialect == "sqlite":
        query = text(
            """
            SELECT
                'SQLite' AS database_name,
                NULL AS database_user,
                'main' AS schema_name,
                NULL AS search_path,
                NULL AS application_name,
                sqlite_version() AS database_version
            """
        )
    else:
        raise HTTPException(
            status_code=501,
            detail=f"Database identity diagnostics do not support dialect '{dialect}'.",
        )

    row = db.execute(query).mappings().first()
    if row is None:
        raise HTTPException(
            status_code=503,
            detail="Database identity query returned no result.",
        )
    return {
        "api_database_mode": settings.API_DATABASE_MODE,
        "dialect": dialect,
        "database": dict(row),
    }
