from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from app.api.deps import get_current_user
from app.models.user import User


router = APIRouter()
UPLOADS_DIRECTORY = Path("uploads").resolve()


@router.get("/{file_path:path}", include_in_schema=False)
def read_upload(
    file_path: str,
    _current_user: User = Depends(get_current_user),
):
    try:
        requested_path = (UPLOADS_DIRECTORY / file_path).resolve(strict=True)
        requested_path.relative_to(UPLOADS_DIRECTORY)
    except (OSError, RuntimeError, ValueError) as error:
        raise HTTPException(status_code=404, detail="File not found") from error

    if not requested_path.is_file():
        raise HTTPException(status_code=404, detail="File not found")

    return FileResponse(requested_path)
