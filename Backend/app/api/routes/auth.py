from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.schemas.user import (
    ChangePasswordRequest,
    ChangePasswordResponse,
    ProfileUpdate,
    ProfileUpdateResponse,
    PublicUserCreate,
    Token,
    UserActivityResponse,
    UserCreate,
    UserResponse,
)
from app.crud import crud_user
from app.core.security import get_password_hash, verify_password, create_access_token
from app.core.config import settings
from app.api.deps import get_current_user
from app.models.user import User
from app.services.profile_image_service import save_profile_image
from app.services.sync_service import queue_sync_change, trigger_background_sync_if_local

router = APIRouter()

@router.post("/register", response_model=UserResponse)
def register(user_in: PublicUserCreate, db: Session = Depends(get_db)):
    if not settings.PUBLIC_REGISTRATION_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Public registration is disabled.",
        )
    # Check if email exists
    if crud_user.get_user_by_email(db, email=user_in.email):
        raise HTTPException(status_code=400, detail="Email already registered")
    # Check if username exists
    if crud_user.get_user_by_username(db, username=user_in.username):
        raise HTTPException(status_code=400, detail="Username already taken")
    
    user = crud_user.create_user(
        db,
        UserCreate(
            username=user_in.username,
            email=user_in.email,
            password=user_in.password,
            role="cashier",
        ),
    )
    return user

@router.post("/login", response_model=Token)
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = crud_user.get_user_by_username(db, username=form_data.username)
    if not user:
        user = crud_user.get_user_by_email(db, email=form_data.username)
    if not user or not verify_password(form_data.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not getattr(user, "is_active", True):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account is inactive.",
        )

    user.last_login = datetime.now(timezone.utc)
    db.add(user)
    crud_user.record_user_activity(db, user.id, "login")
    db.commit()

    access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": user.username, "ver": getattr(user, "token_version", 0)},
        expires_delta=access_token_expires,
    )
    return {"access_token": access_token, "token_type": "bearer"}


@router.get("/me", response_model=UserResponse)
def read_users_me(
    current_user: User = Depends(get_current_user),
):
    return current_user

@router.put("/me", response_model=ProfileUpdateResponse)
def update_users_me(
    user_in: ProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    if user_in.username and user_in.username != current_user.username:
        if crud_user.get_user_by_username(db, username=user_in.username):
            raise HTTPException(status_code=400, detail="Username already taken")
            
    if user_in.email and user_in.email != current_user.email:
        if crud_user.get_user_by_email(db, email=user_in.email):
            raise HTTPException(status_code=400, detail="Email already registered")

    username_changed = bool(user_in.username and user_in.username != current_user.username)
    for field, value in user_in.model_dump(exclude_unset=True).items():
        setattr(current_user, field, value)
    if username_changed:
        current_user.token_version += 1

    db.add(current_user)
    crud_user.record_user_activity(db, current_user.id, "profile_updated")
    queue_sync_change(db, "user", current_user, operation="upsert")
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail="Username or email is already in use.") from error
    db.refresh(current_user)
    trigger_background_sync_if_local(db)
    result = ProfileUpdateResponse.model_validate(current_user)
    if username_changed:
        result.access_token = create_access_token(
            data={"sub": current_user.username, "ver": current_user.token_version},
            expires_delta=timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
        )
    return result


@router.post("/me/password", response_model=ChangePasswordResponse)
def change_my_password(
    password_in: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(password_in.current_password, current_user.hashed_password):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    if password_in.current_password == password_in.new_password:
        raise HTTPException(
            status_code=400,
            detail="Choose a new password different from the current password.",
        )

    current_user.hashed_password = get_password_hash(password_in.new_password)
    current_user.token_version += 1
    db.add(current_user)
    crud_user.record_user_activity(db, current_user.id, "password_changed")
    queue_sync_change(db, "user", current_user, operation="upsert")
    db.commit()
    trigger_background_sync_if_local(db)

    access_token = create_access_token(
        data={"sub": current_user.username, "ver": current_user.token_version},
        expires_delta=timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    )
    return {"access_token": access_token, "token_type": "bearer"}


@router.post("/me/profile-image", response_model=UserResponse)
def upload_my_profile_image(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        image_path = save_profile_image(file.file.read(5 * 1024 * 1024 + 1), current_user.id)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(status_code=500, detail="Could not save the profile image.") from error

    current_user.profile_image = image_path
    db.add(current_user)
    crud_user.record_user_activity(db, current_user.id, "profile_photo_updated")
    queue_sync_change(db, "user", current_user, operation="upsert")
    db.commit()
    db.refresh(current_user)
    trigger_background_sync_if_local(db)
    return current_user


@router.get("/me/activity", response_model=list[UserActivityResponse])
def read_my_activity(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return crud_user.get_user_activity(db, current_user.id)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    current_user.token_version += 1
    db.add(current_user)
    crud_user.record_user_activity(db, current_user.id, "logout")
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
