from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from app.db.database import get_db

# Import Schemas និង Service ថ្មីរបស់យើង
from app.schemas.recommendation_schema import RecommendationResponse, PopularResponse
from app.services.recommendation_service import RecommendationService

router = APIRouter()

@router.get("/recommendations/{customer_id}", response_model=RecommendationResponse)
def get_recommendations(customer_id: int, db: Session = Depends(get_db)):
    """
    ទទួលបានមុខម្ហូបណែនាំសម្រាប់អតិថិជនជាក់លាក់ណាមួយ (Personalized Recommendations)
    """
    result = RecommendationService.get_customer_recommendations(db, customer_id)
    return result

@router.get("/popular", response_model=PopularResponse)
def get_popular_products(db: Session = Depends(get_db)):
    """
    ទទួលបានបញ្ជីមុខម្ហូបដែលលក់ដាច់ជាងគេប្រចាំហាង (Popular Products)
    """
    items = RecommendationService.get_popular_items(db, limit=10)
    return {"items": items}