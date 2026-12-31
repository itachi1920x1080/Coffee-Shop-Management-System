from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, Date, DateTime, Float, ForeignKey, Index, Integer, JSON, String, text

from app.db.database import Base


class DiscountHistory(Base):
    __tablename__ = "discount_history"
    __table_args__ = (
        Index("ix_discount_history_menu_created", "menu_id", "created_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    discount_id = Column(
        Integer,
        ForeignKey("discounts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    menu_id = Column(Integer, nullable=True, index=True)
    menu_name = Column(String(100), nullable=False)
    event = Column(String(30), nullable=False)
    name = Column(String(100), nullable=False)
    discount_type = Column(String(20), nullable=False)
    discount_value = Column(Float, nullable=False)
    discount_unit = Column(String(12), nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    is_active = Column(Boolean, nullable=False)
    description = Column(String(255), nullable=True)
    target_type = Column(String(20), nullable=False, default="all_products", server_default="all_products")
    scope_type = Column(String(20), nullable=True)
    discount_code = Column(String(50), nullable=True)
    category_names = Column(JSON, nullable=False, default=list, server_default=text("'[]'"))
    product_names = Column(JSON, nullable=False, default=list, server_default=text("'[]'"))
    minimum_purchase = Column(Float, nullable=True)
    maximum_discount = Column(Float, nullable=True)
    buy_quantity = Column(Integer, nullable=True)
    get_quantity = Column(Integer, nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=text("CURRENT_TIMESTAMP"),
    )
