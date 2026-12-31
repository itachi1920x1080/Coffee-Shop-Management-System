from pydantic import BaseModel, ConfigDict, Field, field_validator
from typing import List, Optional
from datetime import datetime
from uuid import UUID

class OrderItemBase(BaseModel):
    menu_id: int
    quantity: int = Field(gt=0)

class OrderItemCreate(OrderItemBase):
    pass

class OrderItemMenu(BaseModel):
    name: str
    price: float

    class Config:
        from_attributes = True

class OrderItemResponse(OrderItemBase):
    id: int
    subtotal: float
    discount_amount: float = 0.0
    discount_name: Optional[str] = None
    discount_type: Optional[str] = None
    discount_value: Optional[float] = None
    discount_unit: Optional[str] = None
    discounted_subtotal: float
    original_unit_price: float
    discounted_unit_price: float
    menu: Optional[OrderItemMenu] = None

    class Config:
        from_attributes = True

class OrderBase(BaseModel):
    table_id: Optional[int] = None
    customer_id: Optional[int] = None
    booking_id: Optional[int] = None

class OrderCreate(OrderBase):
    items: List[OrderItemCreate] # Allows creating an order with items immediately
    promotion_code: Optional[str] = Field(default=None, max_length=50)
    idempotency_key: Optional[UUID] = None

    @field_validator("promotion_code")
    @classmethod
    def normalize_promotion_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        code = value.strip().upper()
        if not code:
            return None
        if not all(character.isalnum() or character in "-_" for character in code):
            raise ValueError("Promotion codes may contain only letters, numbers, hyphens, and underscores.")
        return code


class OrderItemPreview(BaseModel):
    menu_id: int
    name: str
    quantity: int
    original_unit_price: float
    subtotal: float
    discount_amount: float
    discount_name: Optional[str] = None
    discount_type: Optional[str] = None
    discount_value: Optional[float] = None
    discount_unit: Optional[str] = None
    discounted_subtotal: float


class OrderPreviewResponse(BaseModel):
    subtotal_amount: float
    discount_amount: float
    item_discount_amount: float
    total_amount: float
    promotion_code: Optional[str] = None
    promotion_name: Optional[str] = None
    items: List[OrderItemPreview]

class OrderResponse(OrderBase):
    id: int
    uuid: Optional[str] = None
    sync_status: Optional[str] = None
    updated_at: Optional[datetime] = None
    order_number: str
    subtotal_amount: float
    discount_amount: float
    item_discount_amount: float
    promotion_code: Optional[str] = None
    total_amount: float
    status: str
    created_at: datetime
    items: List[OrderItemResponse] # Includes the nested items in the response

    model_config = ConfigDict(from_attributes=True)