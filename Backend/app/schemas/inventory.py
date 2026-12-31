from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class InventoryBase(BaseModel):
    item_name: str
    category: str
    quantity: float = Field(ge=0)
    unit: str
    min_stock_level: float = Field(ge=0)


class InventoryCreate(InventoryBase):
    pass


class InventoryUpdate(BaseModel):
    item_name: Optional[str] = None
    category: Optional[str] = None
    quantity: Optional[float] = Field(default=None, ge=0)
    unit: Optional[str] = None
    min_stock_level: Optional[float] = Field(default=None, ge=0)


class InventoryStockUpdate(BaseModel):
    amount: float = Field(gt=0)
    action: str  # "add" or "deduct"


class InventoryUsageProduct(BaseModel):
    menu_id: int
    menu_name: str
    quantity_required: float
    unit: str


class InventoryResponse(InventoryBase):
    id: int
    uuid: Optional[str] = None
    sync_status: Optional[str] = None
    last_updated: datetime
    stock_status: str = "available"
    used_in_products: list[InventoryUsageProduct] = Field(default_factory=list)
    total_deducted: float = 0.0

    model_config = ConfigDict(from_attributes=True)


class InventoryLogBase(BaseModel):
    action: str
    amount: float
    previous_quantity: float
    new_quantity: float
    performed_by: str


class InventoryLogResponse(InventoryLogBase):
    id: int
    uuid: Optional[str] = None
    inventory_id: int
    created_at: datetime
    sync_status: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)
