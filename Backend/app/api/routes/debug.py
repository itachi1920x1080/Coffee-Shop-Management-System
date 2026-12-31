from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import get_current_admin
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
