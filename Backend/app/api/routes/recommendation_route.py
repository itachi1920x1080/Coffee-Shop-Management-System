from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session
from sqlalchemy import func
from pydantic import BaseModel
from typing import Literal, Optional
from app.db.database import get_db
from app.api.deps import get_current_manager, get_current_user

# Import Schemas និង Service ថ្មីរបស់យើង
from app.schemas.recommendation_schema import RecommendationResponse, PopularResponse
from app.services.recommendation_service import RecommendationService
from app.models.recommendation_log import RecommendationLog
from app.models.menu import Menu

class TrackingRequest(BaseModel):
    menu_id: int
    customer_id: Optional[int] = None
    action: Literal["click", "order"]

router = APIRouter()

@router.get(
    "/popular",
    response_model=PopularResponse,
    dependencies=[Depends(get_current_user)],
)
def get_popular_products(db: Session = Depends(get_db)):
    """
    ទទួលបានបញ្ជីមុខម្ហូបដែលលក់ដាច់ជាងគេប្រចាំហាង (Popular Products)
    """
    items = RecommendationService.get_popular_items(db, limit=10)
    return {"items": items}

@router.get(
    "/recommendations/{customer_id}",
    response_model=RecommendationResponse,
    dependencies=[Depends(get_current_user)],
)
def get_recommendations(customer_id: int, db: Session = Depends(get_db)):
    """
    ទទួលបានមុខម្ហូបណែនាំសម្រាប់អតិថិជនជាក់លាក់ណាមួយ (Personalized Recommendations)
    """
    result = RecommendationService.get_customer_recommendations(db, customer_id)
    return result

@router.post(
    "/track",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(get_current_user)],
)
def track_recommendation_action(data: TrackingRequest, db: Session = Depends(get_db)):
    log_entry = RecommendationLog(
        menu_id=data.menu_id,
        customer_id=data.customer_id,
        action=data.action
    )
    db.add(log_entry)
    db.commit()
    return {"message": "Tracking saved successfully"}

@router.get("/analytics", dependencies=[Depends(get_current_manager)])
def get_recommendation_analytics(db: Session = Depends(get_db)):
    total_clicks = db.query(RecommendationLog).filter(RecommendationLog.action == 'click').count()
    total_orders = db.query(RecommendationLog).filter(RecommendationLog.action == 'order').count()
    
    conversion_rate = 0.0
    if total_clicks > 0:
        conversion_rate = round((total_orders / total_clicks) * 100, 2)
        
    most_clicked = (
        db.query(Menu.name, func.count(RecommendationLog.id).label('clicks'))
        .join(RecommendationLog, Menu.id == RecommendationLog.menu_id)
        .filter(RecommendationLog.action == 'click')
        .group_by(Menu.id, Menu.name)
        .order_by(func.count(RecommendationLog.id).desc())
        .first()
    )

    return {
        "total_clicks": total_clicks,
        "total_orders_from_ai": total_orders,
        "conversion_rate_percent": conversion_rate,
        "most_clicked_product": most_clicked.name if most_clicked else "N/A"
    }