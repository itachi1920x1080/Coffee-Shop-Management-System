from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


OutOfStockDisplayMode = Literal["show_badge", "hide"]


class RecipeItemInput(BaseModel):
    inventory_id: int
    quantity_required: float = Field(gt=0, allow_inf_nan=False)


class MenuRecipeUpdate(BaseModel):
    items: list[RecipeItemInput] = Field(default_factory=list)


class RecipeItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: Optional[int] = None
    menu_id: Optional[int] = None
    inventory_id: int
    inventory_name: str
    unit: str
    current_stock: float
    min_stock_level: float
    quantity_required: float
    possible_servings: Optional[int] = None
    is_low_stock: bool = False
    is_insufficient: bool = False


class AvailabilitySettingsResponse(BaseModel):
    out_of_stock_display: OutOfStockDisplayMode = "show_badge"
    updated_at: Optional[datetime] = None


class AvailabilitySettingsUpdate(BaseModel):
    out_of_stock_display: OutOfStockDisplayMode
