from pydantic import BaseModel
from typing import List, Optional

class RecommendationItem(BaseModel):
    menu_id: int
    name: str
    price: float
    image: Optional[str] = None
    score: int
    reason: str

class RecommendationResponse(BaseModel):
    customer_id: int
    type: str  # អាចជា "personalized" ឬ "cold_start"
    recommendations: List[RecommendationItem]

class PopularItem(BaseModel):
    menu_id: int
    name: str
    price: float
    image: Optional[str] = None
    orders: int
    score: int

class PopularResponse(BaseModel):
    items: List[PopularItem]

class TrendingItem(BaseModel):
    menu_id: int
    name: str
    growth: float
    score: int

class TrendingResponse(BaseModel):
    items: List[TrendingItem]