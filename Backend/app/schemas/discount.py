import re
from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator, model_validator


LegacyDiscountType = Literal["all_menu", "individual", "new_drink"]
DiscountUnit = Literal["percentage", "fixed"]
DiscountTargetType = Literal[
    "all_products",
    "categories",
    "products",
    "seasonal",
    "buy_x_get_y",
]
DiscountScopeType = Literal["all_products", "categories", "products"]


class DiscountConfig(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    discount_value: float = Field(gt=0, allow_inf_nan=False)
    discount_unit: DiscountUnit
    start_date: date
    end_date: date
    is_active: bool = True
    description: Optional[str] = Field(default=None, max_length=255)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        name = value.strip()
        if not name:
            raise ValueError("Discount name is required.")
        return name

    @model_validator(mode="after")
    def validate_dates_and_value(self):
        if self.end_date <= self.start_date:
            raise ValueError("End date must be after the start date.")
        if self.discount_unit == "percentage" and self.discount_value > 100:
            raise ValueError("Percentage discount cannot exceed 100%.")
        return self


class NewDrinkDiscountCreate(DiscountConfig):
    pass


class DiscountCreate(DiscountConfig):
    discount_type: Optional[LegacyDiscountType] = None
    menu_id: Optional[int] = None
    target_type: Optional[DiscountTargetType] = None
    scope_type: Optional[DiscountScopeType] = None
    category_ids: list[int] = Field(default_factory=list)
    menu_ids: list[int] = Field(default_factory=list)
    discount_code: Optional[str] = Field(default=None, max_length=50)
    minimum_purchase: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False)
    maximum_discount: Optional[float] = Field(default=None, gt=0, allow_inf_nan=False)
    buy_quantity: Optional[int] = Field(default=None, gt=0)
    get_quantity: Optional[int] = Field(default=None, gt=0)

    @field_validator("discount_code")
    @classmethod
    def normalize_discount_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        code = value.strip().upper()
        if not code:
            return None
        if not re.fullmatch(r"[A-Z0-9_-]{1,50}", code):
            raise ValueError("Discount codes may contain only letters, numbers, hyphens, and underscores.")
        if code == "ACTION_COLOR":
            raise ValueError("This discount code is reserved.")
        return code

    @model_validator(mode="after")
    def validate_target(self):
        target_type = self.target_type
        if target_type is None:
            if self.discount_type == "all_menu":
                target_type = "all_products"
            elif self.discount_type in ("individual", "new_drink"):
                target_type = "products"
            else:
                target_type = "all_products"
            self.target_type = target_type

        if target_type in ("seasonal", "buy_x_get_y"):
            if self.scope_type is None:
                raise ValueError("Choose whether this promotion applies to all products, categories, or products.")
            effective_scope = self.scope_type
        else:
            if self.scope_type is not None:
                raise ValueError("Scope type is only used for seasonal and Buy X Get Y promotions.")
            effective_scope = target_type

        self.category_ids = list(dict.fromkeys(self.category_ids))
        self.menu_ids = list(dict.fromkeys(self.menu_ids))
        if self.menu_id is not None and not self.menu_ids:
            self.menu_ids = [self.menu_id]
        elif self.menu_id is not None and self.menu_id not in self.menu_ids:
            self.menu_ids.append(self.menu_id)

        if effective_scope == "categories":
            if not self.category_ids:
                raise ValueError("Select at least one category.")
            if self.menu_ids:
                raise ValueError("Category promotions cannot include product targets.")
            self.discount_type = "all_menu"
            self.menu_id = None
        elif effective_scope == "products":
            if not self.menu_ids:
                raise ValueError("Select at least one product.")
            if self.category_ids:
                raise ValueError("Product promotions cannot include category targets.")
            self.discount_type = "individual"
            self.menu_id = self.menu_ids[0] if len(self.menu_ids) == 1 else None
        else:
            if self.category_ids or self.menu_ids:
                raise ValueError("All-product promotions cannot include category or product targets.")
            self.discount_type = "all_menu"
            self.menu_id = None

        if target_type == "buy_x_get_y":
            if self.buy_quantity is None or self.get_quantity is None:
                raise ValueError("Buy X Get Y promotions require both quantities.")
            self.discount_value = 100
            self.discount_unit = "percentage"
        elif self.buy_quantity is not None or self.get_quantity is not None:
            raise ValueError("Buy and get quantities are only valid for Buy X Get Y promotions.")

        return self


class DiscountStatusUpdate(BaseModel):
    is_active: bool


class DiscountMenuResponse(BaseModel):
    id: int
    name: str

    model_config = ConfigDict(from_attributes=True)


class DiscountResponse(DiscountCreate):
    id: int
    created_at: datetime
    menu: Optional[DiscountMenuResponse] = None
    category_names: list[str] = Field(default_factory=list)
    product_names: list[str] = Field(default_factory=list)

    @computed_field
    @property
    def status(self) -> str:
        today = date.today()
        if self.end_date < today:
            return "Expired"
        if not self.is_active or self.start_date > today:
            return "Inactive"
        return "Active"

    @computed_field
    @property
    def target_summary(self) -> str:
        scope = self.scope_type if self.target_type in ("seasonal", "buy_x_get_y") else self.target_type
        if scope == "categories":
            target = ", ".join(self.category_names)
        elif scope == "products":
            target = ", ".join(self.product_names)
        else:
            target = "All products"
        if self.target_type == "seasonal":
            return f"Seasonal · {target}"
        if self.target_type == "buy_x_get_y":
            return f"Buy {self.buy_quantity}, get {self.get_quantity} · {target}"
        return target

    model_config = ConfigDict(from_attributes=True)


class DiscountHistoryResponse(BaseModel):
    id: int
    discount_id: Optional[int] = None
    menu_id: Optional[int] = None
    menu_name: str
    event: str
    name: str
    discount_type: LegacyDiscountType
    discount_value: float
    discount_unit: DiscountUnit
    start_date: date
    end_date: date
    is_active: bool
    description: Optional[str] = None
    target_type: DiscountTargetType = "all_products"
    scope_type: Optional[DiscountScopeType] = None
    discount_code: Optional[str] = None
    category_names: list[str] = Field(default_factory=list)
    product_names: list[str] = Field(default_factory=list)
    minimum_purchase: Optional[float] = None
    maximum_discount: Optional[float] = None
    buy_quantity: Optional[int] = None
    get_quantity: Optional[int] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
