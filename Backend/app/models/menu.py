from sqlalchemy import Boolean, Column, Float, ForeignKey, Integer, String
from sqlalchemy.orm import relationship

from app.db.database import Base
from app.models.sync_mixin import SyncMetadataMixin


class Menu(SyncMetadataMixin, Base):
    __tablename__ = "menu"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(500), unique=True, nullable=False)
    category_id = Column(Integer, ForeignKey("categories.id"), nullable=False)
    name = Column(String(100), nullable=False)
    price = Column(Float, nullable=False)
    description = Column(String(255), nullable=True)
    image = Column(String(255), nullable=True)
    status = Column(Boolean, default=True)

    category = relationship("Category", back_populates="menus")
    discounts = relationship(
        "Discount",
        back_populates="menu",
        cascade="all, delete-orphan",
    )
    recipe_items = relationship(
        "MenuRecipeItem",
        back_populates="menu",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
