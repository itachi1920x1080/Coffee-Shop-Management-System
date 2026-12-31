from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.db.database import Base
from app.models.sync_mixin import SyncMetadataMixin


discount_categories = Table(
    "discount_categories",
    Base.metadata,
    Column("discount_id", Integer, ForeignKey("discounts.id", ondelete="CASCADE"), primary_key=True),
    Column("category_id", Integer, ForeignKey("categories.id", ondelete="CASCADE"), primary_key=True),
)

discount_products = Table(
    "discount_products",
    Base.metadata,
    Column("discount_id", Integer, ForeignKey("discounts.id", ondelete="CASCADE"), primary_key=True),
    Column("menu_id", Integer, ForeignKey("menu.id", ondelete="CASCADE"), primary_key=True),
)


class Discount(SyncMetadataMixin, Base):
    __tablename__ = "discounts"
    __table_args__ = (
        CheckConstraint("discount_value > 0", name="ck_discounts_value_positive"),
        CheckConstraint(
            "discount_unit IN ('percentage', 'fixed')",
            name="ck_discounts_unit",
        ),
        CheckConstraint(
            "target_type IN ('all_products', 'categories', 'products', 'seasonal', 'buy_x_get_y')",
            name="ck_discounts_target_type",
        ),
        CheckConstraint(
            "(target_type IN ('all_products', 'categories') AND scope_type IS NULL "
            "AND discount_type = 'all_menu' AND menu_id IS NULL) OR "
            "(target_type = 'products' AND scope_type IS NULL "
            "AND discount_type IN ('individual', 'new_drink')) OR "
            "(target_type IN ('seasonal', 'buy_x_get_y') "
            "AND scope_type IN ('all_products', 'categories', 'products') "
            "AND ((scope_type IN ('all_products', 'categories') "
            "AND discount_type = 'all_menu' AND menu_id IS NULL) OR "
            "(scope_type = 'products' AND discount_type IN ('individual', 'new_drink'))))",
            name="ck_discounts_target_scope",
        ),
        CheckConstraint(
            "discount_unit != 'percentage' OR discount_value <= 100",
            name="ck_discounts_percentage_max",
        ),
        CheckConstraint(
            "minimum_purchase IS NULL OR minimum_purchase >= 0",
            name="ck_discounts_minimum_purchase",
        ),
        CheckConstraint(
            "maximum_discount IS NULL OR maximum_discount > 0",
            name="ck_discounts_maximum_discount",
        ),
        CheckConstraint(
            "(target_type = 'buy_x_get_y' AND buy_quantity > 0 AND get_quantity > 0) OR "
            "(target_type != 'buy_x_get_y' AND buy_quantity IS NULL AND get_quantity IS NULL)",
            name="ck_discounts_buy_get_quantities",
        ),
        UniqueConstraint("discount_code", name="uq_discounts_discount_code"),
        Index("ix_discounts_active_dates", "is_active", "start_date", "end_date"),
        Index("ix_discounts_target_type", "target_type"),
    )

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    discount_type = Column(String(20), nullable=False)
    menu_id = Column(Integer, ForeignKey("menu.id", ondelete="CASCADE"), nullable=True, index=True)
    target_type = Column(String(20), nullable=False, default="all_products", server_default="all_products")
    scope_type = Column(String(20), nullable=True)
    discount_code = Column(String(50), nullable=True)
    discount_value = Column(Float, nullable=False)
    discount_unit = Column(String(12), nullable=False)
    minimum_purchase = Column(Float, nullable=True)
    maximum_discount = Column(Float, nullable=True)
    buy_quantity = Column(Integer, nullable=True)
    get_quantity = Column(Integer, nullable=True)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    description = Column(String(255), nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    menu = relationship("Menu", back_populates="discounts")
    category_targets = relationship(
        "Category",
        secondary=discount_categories,
        order_by="Category.name",
        lazy="selectin",
    )
    product_targets = relationship(
        "Menu",
        secondary=discount_products,
        order_by="Menu.id",
        lazy="selectin",
    )

    @property
    def category_ids(self) -> list[int]:
        return [category.id for category in self.category_targets]

    @property
    def menu_ids(self) -> list[int]:
        if self.product_targets:
            return [product.id for product in self.product_targets]
        return [self.menu_id] if self.menu_id is not None else []

    @property
    def category_names(self) -> list[str]:
        return [category.name for category in self.category_targets]

    @property
    def product_names(self) -> list[str]:
        if self.product_targets:
            return [product.name for product in self.product_targets]
        return [self.menu.name] if self.menu is not None else []

    @property
    def status(self) -> str:
        today = date.today()
        if self.end_date < today:
            return "Expired"
        if not self.is_active or self.start_date > today:
            return "Inactive"
        return "Active"

    @property
    def menu_name(self) -> str | None:
        return self.menu.name if self.menu is not None else None
