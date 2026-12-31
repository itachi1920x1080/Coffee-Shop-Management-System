from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from typing import List
from pathlib import Path

from app.db.database import get_db
from app.api.deps import get_current_manager, get_current_user
from app.schemas.poster_schema import PosterGenerateRequest, PosterGenerateResponse, PosterResponse
from app.services.poster_service import PosterService
from app.models.poster import ProductPoster
from app.models.user import User

router = APIRouter()

@router.post("/generate-poster/{menu_id}", response_model=PosterGenerateResponse)
def generate_poster(
    menu_id: int,
    request: PosterGenerateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_manager),
):
    result = PosterService.generate_and_save_poster(
        db=db,
        menu_id=menu_id,
        format=request.format,
        promotion=request.promotion,
        shop_name=request.shop_name,
        user_id=current_user.id,
    )
    return result

@router.get("/posters/{menu_id}", response_model=List[PosterResponse])
def get_posters_history(
    menu_id: int,
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    posters = db.query(ProductPoster).filter(ProductPoster.menu_id == menu_id).order_by(ProductPoster.created_at.desc()).all()
    return posters

@router.delete("/posters/{poster_id}")
def delete_poster(
    poster_id: int,
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_manager),
):
    poster = db.query(ProductPoster).filter(ProductPoster.id == poster_id).first()
    if not poster:
        raise HTTPException(status_code=404, detail="Poster not found")

    actual_path = _get_poster_file_path(poster.poster_path)
    if actual_path.is_file():
        actual_path.unlink()

    # លុបពី Database
    db.delete(poster)
    db.commit()
    return {"detail": "Poster deleted successfully"}


def _get_poster_file_path(poster_path: str) -> Path:
    posters_dir = Path(PosterService.POSTER_DIR).resolve()
    actual_path = Path(poster_path.lstrip("/\\")).resolve()
    try:
        actual_path.relative_to(posters_dir)
    except ValueError as error:
        raise HTTPException(status_code=404, detail="Poster not found") from error
    return actual_path


@router.get("/posters/{poster_id}/download")
def download_poster(
    poster_id: int,
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    poster = db.query(ProductPoster).filter(ProductPoster.id == poster_id).first()
    if not poster:
        raise HTTPException(status_code=404, detail="Poster not found")

    actual_path = _get_poster_file_path(poster.poster_path)
    if not actual_path.is_file():
        raise HTTPException(status_code=404, detail="Poster not found")

    return FileResponse(
        path=actual_path,
        filename=actual_path.name,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{actual_path.name}"'},
    )
