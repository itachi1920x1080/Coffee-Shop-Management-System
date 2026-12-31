from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict


class CategoryBase(BaseModel):
    name: str
    description: Optional[str] = None
    icon: Optional[str] = None
    status: Optional[str] = "Active"


class CategoryCreate(CategoryBase):
    pass


class CategoryUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    icon: Optional[str] = None
    status: Optional[str] = None


class CategoryMoveProductsRequest(BaseModel):
    target_category_id: int


class CategoryMoveProductsResponse(BaseModel):
    source_category_id: int
    target_category_id: int
    moved_count: int


class CategoryResponse(CategoryBase):
    id: int
    uuid: Optional[str] = None
    sync_status: Optional[str] = None
    updated_at: Optional[datetime] = None
    product_count: int = 0
    active_product_count: int = 0
    order_reference_count: int = 0
    can_delete: bool = True

    model_config = ConfigDict(from_attributes=True)
