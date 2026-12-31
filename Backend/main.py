from contextlib import asynccontextmanager
import os
from urllib.parse import urlparse

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.database import get_api_engine, get_db
from app.db.schema_sync import ensure_local_schema
from app.core.config import settings
from app.services.sync_service import (
    get_sync_status_summary,
    initialize_local_and_sync,
    start_sync_worker,
    stop_sync_worker,
)

# Register SQLAlchemy models before schema initialization
from app.models import (  # noqa: F401
    booking,
    category,
    customer,
    discount,
    discount_history,
    expense,
    inventory,
    menu,
    order,
    payment,
    poster,
    recommendation_log,
    stock_control,
    sync,
    table,
    user,
    user_activity,
    workspace,
)
from app.api.routes import ai
from app.api.routes import auth
from app.api.routes import booking as booking_route
from app.api.routes import category as category_route
from app.api.routes import customer as customer_route
from app.api.routes import dashboard as dashboard_route
from app.api.routes import discount as discount_route
from app.api.routes import debug as debug_route
from app.api.routes import expense as expense_route
from app.api.routes import inventory as inventory_route
from app.api.routes import menu as menu_route
from app.api.routes import order as order_route
from app.api.routes import payment as payment_route
from app.api.routes import poster_route
from app.api.routes import receipt as receipt_route
from app.api.routes import recommendation_route
from app.api.routes import report as report_route
from app.api.routes import settings as settings_route
from app.api.routes import sync as sync_route
from app.api.routes import table as table_route
from app.api.routes import upload as upload_route
from app.api.routes import user as user_route

# Local mode bootstraps SQLite for offline startup. Hosted PostgreSQL is migrated
# explicitly with Alembic before the service starts.
if settings.API_DATABASE_MODE == "local":
    from app.db.database import local_engine

    ensure_local_schema(local_engine)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if settings.API_DATABASE_MODE == "local":
        initialize_local_and_sync()
        start_sync_worker()
        try:
            yield
        finally:
            stop_sync_worker()
        return

    with get_api_engine().connect() as connection:
        connection.execute(text("SELECT 1"))
    yield


app = FastAPI(title="Coffee Shop API", lifespan=lifespan)

os.makedirs("uploads/images", exist_ok=True)
app.include_router(upload_route.router, prefix="/uploads", tags=["Uploads"])

local_origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]
configured_origins = [
    origin.strip().rstrip("/")
    for origin in settings.CORS_ORIGINS.split(",")
    if origin.strip()
]
for origin in configured_origins:
    parsed_origin = urlparse(origin)
    if (
        origin == "*"
        or parsed_origin.scheme not in {"http", "https"}
        or not parsed_origin.netloc
        or parsed_origin.path
        or parsed_origin.query
        or parsed_origin.fragment
    ):
        raise ValueError(
            "CORS_ORIGINS must contain comma-separated HTTP(S) origins without paths or wildcards."
        )

origins = list(dict.fromkeys([*local_origins, *configured_origins]))

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix="/auth", tags=["Authentication"])
app.include_router(category_route.router, prefix="/categories", tags=["Categories"])
app.include_router(menu_route.router, prefix="/menus", tags=["Menus"])
app.include_router(table_route.router, prefix="/tables", tags=["Tables"])
app.include_router(customer_route.router, prefix="/customers", tags=["Customers"])
app.include_router(order_route.router, prefix="/orders", tags=["Orders"])
app.include_router(payment_route.router, prefix="/payments", tags=["Payments"])
app.include_router(receipt_route.router, prefix="/receipts", tags=["Receipts"])
app.include_router(dashboard_route.router, prefix="/dashboard", tags=["Dashboard"])
app.include_router(expense_route.router, prefix="/expenses", tags=["Expenses"])
app.include_router(report_route.router, prefix="/reports", tags=["Reports"])
app.include_router(ai.router, prefix="/ai", tags=["AI Generation"])
app.include_router(user_route.router, prefix="/users", tags=["Users (Staff)"])
app.include_router(inventory_route.router, prefix="/inventory", tags=["Inventory"])
app.include_router(booking_route.router, prefix="/workspace", tags=["Workspace Bookings"])
app.include_router(recommendation_route.router, prefix="/ai", tags=["AI Recommendation"])
app.include_router(poster_route.router, prefix="/ai-poster", tags=["AI Poster Generator"])
app.include_router(discount_route.router, prefix="/discounts", tags=["Discounts"])
app.include_router(debug_route.router, prefix="/debug", tags=["Diagnostics"])
app.include_router(settings_route.router, prefix="/settings", tags=["Settings"])
app.include_router(sync_route.router, prefix="/sync", tags=["Synchronization"])


@app.get("/")
def read_root():
    return {"message": "Coffee Shop API Running"}


@app.get("/db-check")
def check_db_connection(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    sync_summary = get_sync_status_summary(db)
    return {
        "status": "success",
        "message": "Database connection active!",
        "mode": "online" if sync_summary["is_online"] else "offline",
        "database_mode": settings.API_DATABASE_MODE,
        "primary_database": get_api_engine().dialect.name,
        "sync_status": sync_summary["status"],
    }
