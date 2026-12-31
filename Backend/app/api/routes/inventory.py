from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_manager, get_current_user
from app.crud import crud_inventory
from app.db.database import get_db
from app.schemas.inventory import (
    InventoryCreate,
    InventoryLogResponse,
    InventoryResponse,
    InventoryStockUpdate,
    InventoryUpdate,
    InventoryUsageProduct,
)
from app.services.inventory_service import (
    compute_inventory_stock_status,
    get_inventory_usage_summary,
)

router = APIRouter()


def serialize_inventory_items(db: Session, items: list) -> list[InventoryResponse]:
    item_ids = [item.id for item in items]
    usage_map, deducted_map = get_inventory_usage_summary(db, item_ids)
    results = []
    for item in items:
        used_in = [
            InventoryUsageProduct(**entry, unit=item.unit)
            for entry in usage_map.get(item.id, [])
        ]
        results.append(
            InventoryResponse.model_validate(item).model_copy(
                update={
                    "stock_status": compute_inventory_stock_status(item),
                    "used_in_products": used_in,
                    "total_deducted": deducted_map.get(item.id, 0.0),
                }
            )
        )
    return results


def serialize_inventory_item(db: Session, item) -> InventoryResponse:
    return serialize_inventory_items(db, [item])[0]


@router.get("/", response_model=List[InventoryResponse])
def read_inventory_items(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    items = crud_inventory.get_inventory_items(db, skip=skip, limit=limit)
    return serialize_inventory_items(db, items)


@router.post("/", response_model=InventoryResponse)
def create_inventory_item(
    item: InventoryCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_manager),
):
    try:
        created = crud_inventory.create_inventory_item(db=db, item=item)
        return serialize_inventory_item(db, created)
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.put("/{item_id}", response_model=InventoryResponse)
def update_inventory_item(
    item_id: int,
    item_in: InventoryUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_manager),
):
    db_item = crud_inventory.get_inventory_item(db, item_id=item_id)
    if not db_item:
        raise HTTPException(status_code=404, detail="Item not found")
    try:
        updated = crud_inventory.update_inventory_item(db=db, db_item=db_item, item_in=item_in)
        return serialize_inventory_item(db, updated)
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.put("/{item_id}/stock", response_model=InventoryResponse)
def update_stock_level(
    item_id: int,
    stock_update: InventoryStockUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_manager),
):
    db_item = crud_inventory.get_inventory_item(db, item_id=item_id)
    if not db_item:
        raise HTTPException(status_code=404, detail="Item not found")
    if stock_update.action not in ["add", "deduct"]:
        raise HTTPException(status_code=400, detail="Action must be 'add' or 'deduct'")
    try:
        updated = crud_inventory.update_stock_level(
            db=db,
            db_item=db_item,
            amount=stock_update.amount,
            action=stock_update.action,
            performed_by=current_user.username,
        )
        return serialize_inventory_item(db, updated)
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.get("/{item_id}/logs", response_model=List[InventoryLogResponse])
def read_inventory_logs(
    item_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    db_item = crud_inventory.get_inventory_item(db, item_id=item_id)
    if not db_item:
        raise HTTPException(status_code=404, detail="Item not found")
    return crud_inventory.get_inventory_logs(db, item_id=item_id)


@router.delete("/{item_id}")
def delete_inventory_item(
    item_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_manager),
):
    db_item = crud_inventory.get_inventory_item(db, item_id=item_id)
    if not db_item:
        raise HTTPException(status_code=404, detail="Item not found")
    try:
        crud_inventory.delete_inventory_item(db=db, db_item=db_item)
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(error)) from error
    return {"message": "Item deleted successfully"}
