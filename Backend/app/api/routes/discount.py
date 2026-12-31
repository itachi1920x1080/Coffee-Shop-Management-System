from typing import List

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_admin, get_current_manager
from app.crud import crud_discount
from app.db.database import get_db
from app.models.user import User
from app.schemas.discount import (
    DiscountCreate,
    DiscountHistoryResponse,
    DiscountResponse,
    DiscountStatusUpdate,
)


router = APIRouter()


@router.get("/", response_model=List[DiscountResponse])
def read_discounts(
    skip: int = 0,
    limit: int = 500,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_manager),
):
    return crud_discount.get_discounts(db, skip=skip, limit=limit)


@router.post(
    "/",
    response_model=DiscountResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_discount(
    discount_in: DiscountCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_manager),
):
    try:
        return crud_discount.create_discount(db, discount_in)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.get("/history", response_model=List[DiscountHistoryResponse])
def read_discount_history(
    menu_id: int | None = None,
    discount_id: int | None = None,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_manager),
):
    return crud_discount.get_discount_history(
        db,
        menu_id=menu_id,
        discount_id=discount_id,
        limit=min(max(limit, 1), 500),
    )


@router.get("/{discount_id}", response_model=DiscountResponse)
def read_discount(
    discount_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_manager),
):
    discount = crud_discount.get_discount(db, discount_id)
    if discount is None:
        raise HTTPException(status_code=404, detail="Discount not found.")
    return discount


@router.put("/{discount_id}", response_model=DiscountResponse)
def update_discount(
    discount_id: int,
    discount_in: DiscountCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_manager),
):
    discount = crud_discount.get_discount(db, discount_id)
    if discount is None:
        raise HTTPException(status_code=404, detail="Discount not found.")
    try:
        return crud_discount.update_discount(db, discount, discount_in)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.patch("/{discount_id}/status", response_model=DiscountResponse)
def update_discount_status(
    discount_id: int,
    status_in: DiscountStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_manager),
):
    discount = crud_discount.get_discount(db, discount_id)
    if discount is None:
        raise HTTPException(status_code=404, detail="Discount not found.")
    try:
        return crud_discount.set_discount_active(db, discount, status_in.is_active)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.delete("/{discount_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_discount(
    discount_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin),
):
    discount = crud_discount.get_discount(db, discount_id)
    if discount is None:
        raise HTTPException(status_code=404, detail="Discount not found.")
    crud_discount.delete_discount(db, discount)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
