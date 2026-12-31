from typing import Annotated, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_manager, get_current_user
from app.crud import crud_category
from app.db.database import get_db
from app.models.user import User
from app.schemas.category import (
    CategoryCreate,
    CategoryMoveProductsRequest,
    CategoryMoveProductsResponse,
    CategoryResponse,
    CategoryUpdate,
)

router = APIRouter()


def _serialize_categories(db: Session, categories: list) -> list[CategoryResponse]:
    stats = crud_category.get_category_stats(db, [cat.id for cat in categories])
    result = []
    for cat in categories:
        cat_stats = stats.get(
            cat.id,
            {"product_count": 0, "active_product_count": 0, "order_reference_count": 0},
        )
        can_delete = cat_stats["product_count"] == 0
        result.append(
            CategoryResponse.model_validate(cat).model_copy(
                update={
                    **cat_stats,
                    "can_delete": can_delete,
                }
            )
        )
    return result


def _serialize_category(db: Session, category) -> CategoryResponse:
    return _serialize_categories(db, [category])[0]


@router.post("/", response_model=CategoryResponse, status_code=status.HTTP_201_CREATED)
def create_category(
    category_in: CategoryCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_manager),
):
    if not category_in.name or not category_in.name.strip():
        raise HTTPException(status_code=400, detail="Category name is required")
    category = crud_category.get_category_by_name(db, name=category_in.name)
    if category:
        raise HTTPException(status_code=400, detail="Category with this name already exists")
    created = crud_category.create_category(db, category=category_in)
    return _serialize_category(db, created)


@router.get("/", response_model=List[CategoryResponse])
def read_categories(
    skip: int = 0,
    limit: int = 100,
    search: Annotated[Optional[str], Query()] = None,
    status_filter: Annotated[Optional[str], Query(alias="status")] = None,
    include_archived: Annotated[bool, Query()] = True,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    categories = crud_category.get_categories(
        db,
        skip=skip,
        limit=limit,
        search=search,
        status=status_filter,
        include_archived=include_archived,
    )
    return _serialize_categories(db, categories)


@router.get("/{category_id}", response_model=CategoryResponse)
def read_category(
    category_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    category = crud_category.get_category(db, category_id=category_id)
    if not category:
        raise HTTPException(status_code=404, detail="Category not found")
    return _serialize_category(db, category)


@router.put("/{category_id}", response_model=CategoryResponse)
def update_category(
    category_id: int,
    category_in: CategoryUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_manager),
):
    category = crud_category.get_category(db, category_id=category_id)
    if not category:
        raise HTTPException(status_code=404, detail="Category not found")

    if category_in.name is not None:
        if not category_in.name.strip():
            raise HTTPException(status_code=400, detail="Category name cannot be empty")
        existing_category = crud_category.get_category_by_name(db, name=category_in.name)
        if existing_category and existing_category.id != category_id:
            raise HTTPException(status_code=400, detail="Category name already exists")

    updated = crud_category.update_category(db, db_category=category, category_in=category_in)
    return _serialize_category(db, updated)


@router.post("/{category_id}/archive", response_model=CategoryResponse)
def archive_category(
    category_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_manager),
):
    category = crud_category.get_category(db, category_id=category_id)
    if not category:
        raise HTTPException(status_code=404, detail="Category not found")
    archived = crud_category.archive_category(db, db_category=category)
    return _serialize_category(db, archived)


@router.post("/{category_id}/restore", response_model=CategoryResponse)
def restore_category(
    category_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_manager),
):
    category = crud_category.get_category(db, category_id=category_id)
    if not category:
        raise HTTPException(status_code=404, detail="Category not found")
    restored = crud_category.restore_category(db, db_category=category)
    return _serialize_category(db, restored)


@router.post("/{category_id}/move-products", response_model=CategoryMoveProductsResponse)
def move_category_products(
    category_id: int,
    move_in: CategoryMoveProductsRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_manager),
):
    category = crud_category.get_category(db, category_id=category_id)
    if not category:
        raise HTTPException(status_code=404, detail="Category not found")
    try:
        moved_count = crud_category.move_category_products(
            db,
            source_category=category,
            target_category_id=move_in.target_category_id,
        )
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {
        "source_category_id": category_id,
        "target_category_id": move_in.target_category_id,
        "moved_count": moved_count,
    }


@router.delete("/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_category(
    category_id: int,
    move_to_category_id: Annotated[Optional[int], Query()] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_manager),
):
    category = crud_category.get_category(db, category_id=category_id)
    if not category:
        raise HTTPException(status_code=404, detail="Category not found")
    try:
        crud_category.delete_category(
            db,
            db_category=category,
            move_to_category_id=move_to_category_id,
        )
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(error)) from error
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Cannot delete this category because it contains existing products or references. Archive it or move its products first.",
        )
    return None
