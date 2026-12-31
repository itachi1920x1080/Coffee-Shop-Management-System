from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.security import get_password_hash
from app.models.user import User
from app.models.user_activity import UserActivity
from app.schemas.user import UserCreate, UserUpdate
from app.services.sync_service import queue_sync_change, trigger_background_sync_if_local


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.query(User).filter(User.email == email).first()


def get_user_by_username(db: Session, username: str) -> User | None:
    return db.query(User).filter(User.username == username).first()


def get_user(db: Session, user_id: int) -> User | None:
    return db.query(User).filter(User.id == user_id).first()


def get_users(db: Session, skip: int = 0, limit: int = 100):
    return db.query(User).offset(skip).limit(limit).all()


def create_user(db: Session, user: UserCreate) -> User:
    hashed_password = get_password_hash(user.password)
    db_user = User(
        username=user.username,
        email=user.email,
        hashed_password=hashed_password,
        role=getattr(user, "role", None) or "cashier",
        is_active=True,
    )
    db.add(db_user)
    db.flush()
    queue_sync_change(db, "user", db_user, operation="upsert")
    db.commit()
    db.refresh(db_user)
    trigger_background_sync_if_local(db)
    return db_user


def update_user(db: Session, db_user: User, user_in: UserUpdate) -> User:
    update_data = user_in.model_dump(exclude_unset=True)
    if "password" in update_data and update_data["password"]:
        hashed_password = get_password_hash(update_data["password"])
        update_data["hashed_password"] = hashed_password
        del update_data["password"]
        db_user.token_version = int(db_user.token_version or 0) + 1

    for field, value in update_data.items():
        setattr(db_user, field, value)

    db_user.updated_at = datetime.now(timezone.utc)
    db.add(db_user)
    db.flush()
    queue_sync_change(db, "user", db_user, operation="upsert")
    db.commit()
    db.refresh(db_user)
    trigger_background_sync_if_local(db)
    return db_user


def record_user_activity(
    db: Session,
    user_id: int,
    event: str,
    details: str | None = None,
) -> None:
    db.add(
        UserActivity(
            user_id=user_id,
            event=event,
            details=details,
        )
    )


def get_user_activity(db: Session, user_id: int, limit: int = 20) -> list[UserActivity]:
    return (
        db.query(UserActivity)
        .filter(UserActivity.user_id == user_id)
        .order_by(UserActivity.created_at.desc(), UserActivity.id.desc())
        .limit(limit)
        .all()
    )


def delete_user(db: Session, db_user: User) -> User:
    queue_sync_change(db, "user", db_user, operation="delete")
    db.delete(db_user)
    db.commit()
    trigger_background_sync_if_local(db)
    return db_user
