from sqlalchemy.orm import Session
from sqlalchemy import func, desc
from datetime import datetime, timedelta, timezone

# Import Models របស់អ្នកដែលមានស្រាប់
from app.models.menu import Menu
from app.models.order import Order, OrderItem
# បញ្ជាក់៖ ត្រូវប្រាកដថាអ្នក import ត្រូវផ្លូវ (Path) ទៅកាន់ models របស់អ្នក

class RecommendationService:
    
    @staticmethod
    def get_popular_items(db: Session, limit: int = 10):
        """ទាញយកមុខម្ហូបដែលលក់ដាច់បំផុតទូទាំងហាង"""
        popular_items = (
            db.query(
                Menu.id.label("menu_id"),
                Menu.name.label("name"),
                Menu.price.label("price"),
                Menu.image.label("image"),
                func.sum(OrderItem.quantity).label("total_orders")
            )
            .join(OrderItem, Menu.id == OrderItem.menu_id)
            .join(Order, Order.id == OrderItem.order_id)
            .filter(Menu.status == True)          # យកតែមុខម្ហូបដែលមានស្តុក
            .filter(Order.status == "Paid")       # យកតែវិក្កយបត្រដែលបានគិតលុយរួច
            .group_by(Menu.id, Menu.name, Menu.price, Menu.image)
            .order_by(desc("total_orders"))
            .limit(limit)
            .all()
        )
        
        result = []
        if popular_items:
            # កំណត់ពិន្ទុអតិបរមា (Max Orders) យកធ្វើជាគោល (100%)
            max_orders = popular_items[0].total_orders or 1
            for item in popular_items:
                score = int((item.total_orders / max_orders) * 100)
                result.append({
                    "menu_id": item.menu_id,
                    "name": item.name,
                    "price": item.price,
                    "image": item.image,
                    "orders": int(item.total_orders),
                    "score": score
                })
        return result

    @staticmethod
    def get_customer_recommendations(db: Session, customer_id: int, limit: int = 5):
        """ណែនាំមុខម្ហូបសម្រាប់អតិថិជនម្នាក់ៗ (Personalized or Cold Start)"""
        
        # ១. ពិនិត្យមើលប្រវត្តិទិញរបស់អតិថិជននេះ
        customer_history = (
            db.query(
                Menu.id.label("menu_id"),
                Menu.name.label("name"),
                Menu.price.label("price"),
                Menu.image.label("image"),
                func.sum(OrderItem.quantity).label("total_bought")
            )
            .join(OrderItem, Menu.id == OrderItem.menu_id)
            .join(Order, Order.id == OrderItem.order_id)
            .filter(Order.customer_id == customer_id)
            .filter(Order.status == "Paid")
            .filter(Menu.status == True)
            .group_by(Menu.id, Menu.name, Menu.price, Menu.image)
            .order_by(desc("total_bought"))
            .all()
        )

        recommendations = []

        # ករណីទី ១៖ Cold Start Problem (អតិថិជនថ្មី មិនមានប្រវត្តិទិញ)
        if not customer_history:
            popular = RecommendationService.get_popular_items(db, limit)
            for item in popular:
                recommendations.append({
                    "menu_id": item["menu_id"],
                    "name": item["name"],
                    "price": item["price"],
                    "image": item["image"],
                    "score": item["score"],
                    "reason": "This is one of our most popular products."
                })
            return {"customer_id": customer_id, "type": "cold_start", "recommendations": recommendations}

        # ករណីទី ២៖ Personalized Recommendation (អតិថិជនចាស់)
        # គណនាពិន្ទុ (Scoring) ផ្អែកលើការទិញញឹកញាប់
        max_bought = customer_history[0].total_bought or 1
        for item in customer_history[:limit]:
            score = int((item.total_bought / max_bought) * 100)
            reason = "You frequently order this item."
            # បន្ថែមពិន្ទុ 100 ឲ្យស្មើនឹង Perfect Match
            recommendations.append({
                "menu_id": item.menu_id,
                "name": item.name,
                "price": item.price,
                "image": item.image,
                "score": min(score + 15, 99), # បូកពិន្ទុបន្ថែមតិចតួច
                "reason": reason
            })
            
        return {"customer_id": customer_id, "type": "personalized", "recommendations": recommendations}