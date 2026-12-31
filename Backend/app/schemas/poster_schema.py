from pydantic import BaseModel
from typing import Optional
from datetime import datetime

class PosterGenerateRequest(BaseModel):
    format: str = "square" # square, portrait, story
    promotion: Optional[str] = None
    shop_name: Optional[str] = "My Coffee Shop"

class PosterResponse(BaseModel):
    id: int
    menu_id: int
    poster_path: str
    format: str
    created_at: datetime

    class Config:
        from_attributes = True

class PosterGenerateResponse(BaseModel):
    id: int
    menu_id: int
    product_name: str
    poster_path: str
    poster_url: str
    status: str
