import logging
import os
from typing import Annotated, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.api.deps import get_current_manager, get_current_user
from app.crud import crud_category, crud_menu
from app.db.database import get_db
from app.models.user import User
from app.schemas.availability import MenuRecipeUpdate, RecipeItemResponse
from app.schemas.menu import MenuCreate, MenuResponse, MenuUpdate
from app.services.availability_settings import get_out_of_stock_display
from app.services.discount_service import (
    get_active_discount_map,
    get_promotion_preview_menu_ids,
    menu_price_fields,
)
from app.services.inventory_service import compute_menu_availability
from app.services.menu_image_service import (
    generate_product_image,
    save_uploaded_product_image,
)

router = APIRouter()
logger = logging.getLogger(__name__)

UPLOAD_DIR = "uploads/images"
os.makedirs(UPLOAD_DIR, exist_ok=True)


def serialize_menus(
    db: Session,
    menus,
    include_internal_stock_details: bool = True,
) -> list[MenuResponse]:
    menu_ids = [menu.id for menu in menus]
    discounts = get_active_discount_map(db, menu_ids)
    preview_menu_ids = get_promotion_preview_menu_ids(db, menu_ids)
    serialized = []
    for menu in menus:
        availability = compute_menu_availability(menu)
        if not include_internal_stock_details:
            for field in (
                "available_quantity",
                "low_stock_ingredients",
                "out_of_stock_ingredients",
                "recipe_items",
            ):
                availability.pop(field, None)
        payload = {
            "id": menu.id,
            "uuid": getattr(menu, "uuid", None),
            "sync_status": getattr(menu, "sync_status", None),
            "updated_at": getattr(menu, "updated_at", None),
            "code": menu.code,
            "category_id": menu.category_id,
            "name": menu.name,
            "price": menu.price,
            "description": menu.description,
            "image": menu.image,
            "status": bool(menu.status),
            "category": menu.category,
            **menu_price_fields(menu, discounts.get(menu.id)),
            "requires_promotion_preview": menu.id in preview_menu_ids,
            **availability,
        }
        serialized.append(MenuResponse.model_validate(payload))
    return serialized


def serialize_menu(
    db: Session,
    menu,
    include_internal_stock_details: bool = True,
) -> MenuResponse:
    return serialize_menus(
        db,
        [menu],
        include_internal_stock_details=include_internal_stock_details,
    )[0]


@router.post("/", response_model=MenuResponse, status_code=status.HTTP_201_CREATED)
def create_menu(
    menu_in: MenuCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_manager),
):
    category = crud_category.get_category(db, category_id=menu_in.category_id)
    if not category:
        raise HTTPException(status_code=400, detail="Category does not exist")

    if crud_menu.get_menu_by_code(db, code=menu_in.code):
        raise HTTPException(status_code=400, detail="Menu code already exists")

    try:
        db_menu = crud_menu.create_menu(db, menu=menu_in)
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(error)) from error

    try:
        image_path = generate_product_image(
            db_menu.name,
            db_menu.description,
            file_stem=f"menu-{db_menu.id}",
        )
        db_menu = crud_menu.update_menu_image(db, db_menu=db_menu, image_path=image_path)
    except RuntimeError:
        logger.warning("Could not generate a product image for menu id %s.", db_menu.id, exc_info=True)

    return serialize_menu(db, db_menu)


@router.get("/", response_model=List[MenuResponse])
def read_menus(
    skip: int = 0,
    limit: int = 200,
    pos_view: Annotated[bool, Query()] = False,
    search: Annotated[Optional[str], Query()] = None,
    category_id: Annotated[Optional[int], Query()] = None,
    availability_status: Annotated[Optional[str], Query()] = None,
    db: Session = Depends(get_db),
):
    menus = crud_menu.get_menus(
        db,
        skip=skip,
        limit=limit,
        search=search,
        category_id=category_id,
    )
    items = serialize_menus(db, menus, include_internal_stock_details=False)

    if pos_view:
        display_mode = get_out_of_stock_display(db)
        if display_mode == "hide":
            items = [item for item in items if item.is_available]

    if availability_status:
        normalized = availability_status.strip().lower()
        items = [item for item in items if item.availability_status == normalized]

    return items


@router.get("/by-uuid/{menu_uuid}", response_model=MenuResponse)
def read_menu_by_uuid(menu_uuid: UUID, db: Session = Depends(get_db)):
    menu = crud_menu.get_menu_by_uuid(db, menu_uuid=str(menu_uuid))
    if not menu:
        raise HTTPException(status_code=404, detail="Menu not found")
    return serialize_menu(db, menu, include_internal_stock_details=False)


@router.get("/{menu_id}", response_model=MenuResponse)
def read_menu(menu_id: int, db: Session = Depends(get_db)):
    menu = crud_menu.get_menu(db, menu_id=menu_id)
    if not menu:
        raise HTTPException(status_code=404, detail="Menu not found")
    return serialize_menu(db, menu, include_internal_stock_details=False)


@router.get("/{menu_id}/recipe", response_model=List[RecipeItemResponse])
def read_menu_recipe(
    menu_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_manager),
):
    menu = crud_menu.get_menu(db, menu_id=menu_id)
    if not menu:
        raise HTTPException(status_code=404, detail="Menu not found")
    return compute_menu_availability(menu)["recipe_items"]


@router.put("/{menu_id}/recipe", response_model=MenuResponse)
def update_menu_recipe(
    menu_id: int,
    recipe_in: MenuRecipeUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_manager),
):
    menu = crud_menu.get_menu(db, menu_id=menu_id)
    if not menu:
        raise HTTPException(status_code=404, detail="Menu not found")
    try:
        updated = crud_menu.update_menu_recipe(db, db_menu=menu, recipe_items=recipe_in.items)
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(error)) from error
    return serialize_menu(db, updated)


@router.put("/{menu_id}", response_model=MenuResponse)
def update_menu(
    menu_id: int,
    menu_in: MenuUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_manager),
):
    menu = crud_menu.get_menu(db, menu_id=menu_id)
    if not menu:
        raise HTTPException(status_code=404, detail="Menu not found")
    try:
        updated_menu = crud_menu.update_menu(db, db_menu=menu, menu_in=menu_in)
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(error)) from error
    return serialize_menu(db, updated_menu)


@router.post("/{menu_id}/image", response_model=MenuResponse)
def upload_menu_image(
    menu_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_manager),
):
    menu = crud_menu.get_menu(db, menu_id=menu_id)
    if not menu:
        raise HTTPException(status_code=404, detail="Menu not found")

    try:
        image_url = save_uploaded_product_image(
            file.file.read(10 * 1024 * 1024 + 1),
            file_stem=f"menu-{menu_id}",
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except OSError as error:
        logger.exception("Could not save uploaded product image for menu id %s.", menu_id)
        raise HTTPException(status_code=500, detail="Could not save the product image.") from error

    try:
        updated_menu = crud_menu.update_menu_image(db, db_menu=menu, image_path=image_url)
        return serialize_menu(db, updated_menu)
    except OperationalError as error:
        db.rollback()
        logger.exception("Database connection failed while saving image for menu id %s.", menu_id)
        raise HTTPException(
            status_code=503,
            detail="Database connection was interrupted while saving the image. Please retry the upload.",
        ) from error


@router.post("/{menu_id}/generate-image", response_model=MenuResponse)
def generate_menu_image(
    menu_id: int,
    prompt: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_manager),
):
    menu = crud_menu.get_menu(db, menu_id=menu_id)
    if not menu:
        raise HTTPException(status_code=404, detail="Menu not found")

    try:
        image_path = generate_product_image(
            menu.name,
            menu.description,
            file_stem=f"menu-{menu_id}",
        )
    except RuntimeError as error:
        raise HTTPException(
            status_code=502,
            detail="Could not generate a product image. Upload an image or try again later.",
        ) from error
    updated_menu = crud_menu.update_menu_image(db, db_menu=menu, image_path=image_path)
    return serialize_menu(db, updated_menu)


@router.delete("/{menu_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_menu(
    menu_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_manager),
):
    menu = crud_menu.get_menu(db, menu_id=menu_id)
    if not menu:
        raise HTTPException(status_code=404, detail="Menu not found")

    try:
        crud_menu.delete_menu(db, db_menu=menu)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail="Cannot delete this menu item because it is associated with existing orders. Please consider making it unavailable instead.",
        )
    return None
