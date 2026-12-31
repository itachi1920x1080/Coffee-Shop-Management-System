from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.availability import RecipeItemInput, RecipeItemResponse
from app.schemas.category import CategoryResponse
from app.schemas.discount import NewDrinkDiscountCreate


class MenuBase(BaseModel):
    code: str
    category_id: int
    name: str
    price: float
    description: Optional[str] = None
    status: bool = True


class MenuCreate(MenuBase):
    introductory_discount: Optional[NewDrinkDiscountCreate] = None
    recipe_items: Optional[list[RecipeItemInput]] = None


class MenuUpdate(BaseModel):
    code: Optional[str] = None
    category_id: Optional[int] = None
    name: Optional[str] = None
    price: Optional[float] = None
    description: Optional[str] = None
    status: Optional[bool] = None
    recipe_items: Optional[list[RecipeItemInput]] = None


class MenuResponse(MenuBase):
    id: int
    uuid: Optional[str] = None
    sync_status: Optional[str] = None
    updated_at: Optional[datetime] = None
    image: Optional[str] = None
    category: Optional[CategoryResponse] = None
    final_price: Optional[float] = None
    discount_amount: float = 0.0
    discount_id: Optional[int] = None
    discount_name: Optional[str] = None
    discount_type: Optional[str] = None
    discount_value: Optional[float] = None
    discount_unit: Optional[str] = None
    discount_target_type: Optional[str] = None
    requires_promotion_preview: bool = False
    stock_status: str = "in_stock"
    availability_status: str = "available"
    is_available: bool = True
    available_quantity: Optional[int] = None
    low_stock_ingredients: list[str] = Field(default_factory=list)
    out_of_stock_ingredients: list[str] = Field(default_factory=list)
    recipe_items: list[RecipeItemResponse] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)
