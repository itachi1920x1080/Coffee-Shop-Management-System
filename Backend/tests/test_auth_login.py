from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.api.routes import auth
from app.api.deps import get_current_user
from app.core.security import create_access_token
from app.schemas.user import (
    ChangePasswordRequest,
    ProfileUpdate,
    PublicUserCreate,
    UserCreate,
    UserUpdate,
)


def test_login_accepts_email(monkeypatch):
    user = SimpleNamespace(
        id=1,
        username="barista",
        email="barista@example.com",
        hashed_password="hashed",
        is_active=True,
        token_version=0,
    )
    db = Mock()
    lookups = []

    def get_user_by_username(db, username):
        lookups.append(("username", username))
        return None

    def get_user_by_email(db, email):
        lookups.append(("email", email))
        return user

    monkeypatch.setattr(auth.crud_user, "get_user_by_username", get_user_by_username)
    monkeypatch.setattr(auth.crud_user, "get_user_by_email", get_user_by_email)
    monkeypatch.setattr(auth, "verify_password", lambda password, hashed: True)
    monkeypatch.setattr(auth, "create_access_token", lambda data, expires_delta: "test-token")

    result = auth.login(
        form_data=SimpleNamespace(username="barista@example.com", password="secret"),
        db=db,
    )

    assert result == {"access_token": "test-token", "token_type": "bearer"}
    assert lookups == [
        ("username", "barista@example.com"),
        ("email", "barista@example.com"),
    ]
    db.commit.assert_called_once()


def test_public_registration_rejects_role_assignment():
    with pytest.raises(ValidationError):
        PublicUserCreate(
            username="new-user",
            email="new@example.com",
            password="strong-password",
            role="admin",
        )


def test_public_registration_is_disabled_by_default(monkeypatch):
    monkeypatch.setattr(auth.settings, "PUBLIC_REGISTRATION_ENABLED", False)
    db = Mock()

    with pytest.raises(HTTPException) as error:
        auth.register(
            PublicUserCreate(
                username="new-user",
                email="new@example.com",
                password="strong-password",
            ),
            db=db,
        )

    assert error.value.status_code == 403
    db.query.assert_not_called()


@pytest.mark.parametrize(
    "schema, values",
    [
        (UserCreate, {"username": "short", "email": "short@example.com", "role": "cashier"}),
        (UserUpdate, {}),
    ],
)
def test_admin_user_password_fields_require_minimum_length(schema, values):
    with pytest.raises(ValidationError):
        schema(password="short", **values)


def test_password_change_requires_current_password(monkeypatch):
    monkeypatch.setattr(auth, "verify_password", lambda plain, hashed: False)
    user = SimpleNamespace(hashed_password="stored-hash", token_version=0)

    with pytest.raises(HTTPException) as error:
        auth.change_my_password(
            ChangePasswordRequest(
                current_password="wrong-password",
                new_password="new-strong-password",
            ),
            current_user=user,
            db=Mock(),
        )

    assert error.value.status_code == 400
    assert error.value.detail == "Current password is incorrect."


def test_password_change_rotates_tokens_and_preserves_the_signed_in_session(monkeypatch):
    monkeypatch.setattr(auth, "verify_password", lambda plain, hashed: True)
    monkeypatch.setattr(auth, "get_password_hash", lambda password: "new-hash")
    monkeypatch.setattr(
        auth,
        "create_access_token",
        lambda data, expires_delta: f"{data['sub']}:{data['ver']}",
    )
    user = SimpleNamespace(
        id=7,
        username="barista",
        hashed_password="old-hash",
        token_version=2,
    )
    db = Mock()

    result = auth.change_my_password(
        ChangePasswordRequest(
            current_password="old-password",
            new_password="new-strong-password",
        ),
        current_user=user,
        db=db,
    )

    assert user.hashed_password == "new-hash"
    assert user.token_version == 3
    assert result == {"access_token": "barista:3", "token_type": "bearer"}
    db.commit.assert_called_once()


def test_profile_update_cannot_change_role_or_account_status(monkeypatch):
    monkeypatch.setattr(auth.crud_user, "get_user_by_username", lambda db, username: None)
    monkeypatch.setattr(auth.crud_user, "get_user_by_email", lambda db, email: None)
    user = SimpleNamespace(
        id=7,
        username="barista",
        email="barista@example.com",
        role="manager",
        is_active=True,
        full_name=None,
        phone=None,
        notification_preferences={"email": True, "in_app": True},
    )
    db = Mock()
    update = ProfileUpdate(
        full_name="Coffee Barista",
        phone="012 345 678",
        notification_preferences={"email": False, "in_app": True},
    )

    result = auth.update_users_me(update, current_user=user, db=db)

    assert result.role == "manager"
    assert result.is_active is True
    assert result.full_name == "Coffee Barista"
    assert result.phone == "012 345 678"
    db.commit.assert_called_once()


def test_username_change_rotates_token_to_the_new_username(monkeypatch):
    monkeypatch.setattr(auth.crud_user, "get_user_by_username", lambda db, username: None)
    monkeypatch.setattr(auth.crud_user, "get_user_by_email", lambda db, email: None)
    monkeypatch.setattr(
        auth,
        "create_access_token",
        lambda data, expires_delta: f"{data['sub']}:{data['ver']}",
    )
    user = SimpleNamespace(
        id=7,
        username="barista",
        email="barista@example.com",
        role="manager",
        is_active=True,
        token_version=2,
        notification_preferences={"email": True, "in_app": True},
    )
    db = Mock()

    result = auth.update_users_me(
        ProfileUpdate(username="coffee-manager"),
        current_user=user,
        db=db,
    )

    assert user.username == "coffee-manager"
    assert user.token_version == 3
    assert result.access_token == "coffee-manager:3"


def test_logout_revokes_existing_tokens():
    user = SimpleNamespace(id=7, token_version=4)
    db = Mock()

    response = auth.logout(current_user=user, db=db)

    assert response.status_code == 204
    assert user.token_version == 5
    db.commit.assert_called_once()


def test_old_token_version_is_rejected():
    user = SimpleNamespace(
        username="barista",
        is_active=True,
        token_version=2,
    )
    db = Mock()
    query = db.query.return_value
    query.filter.return_value.first.return_value = user
    token = create_access_token({"sub": "barista", "ver": 1})

    with pytest.raises(HTTPException) as error:
        get_current_user(token=token, db=db)

    assert error.value.status_code == 401


def test_admin_password_update_increments_token_version_and_queues_sync(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    from app.crud import crud_user
    from app.models.sync import SyncOutbox
    from app.models.user import User
    from app.schemas.user import UserUpdate

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    User.__table__.create(engine)
    SyncOutbox.__table__.create(engine)
    db = Session(engine)
    user = User(
        username="barista",
        email="barista@example.com",
        hashed_password="old-hash",
        role="cashier",
        token_version=2,
    )
    db.add(user)
    db.commit()
    monkeypatch.setattr(crud_user, "get_password_hash", lambda password: "new-hash")
    monkeypatch.setattr(crud_user, "trigger_background_sync_if_local", lambda db: None)

    try:
        updated_user = crud_user.update_user(
            db,
            user,
            UserUpdate(password="new-secure-password"),
        )

        assert updated_user.hashed_password == "new-hash"
        assert updated_user.token_version == 3
        outbox = db.query(SyncOutbox).filter(SyncOutbox.entity_type == "user").one()
        assert outbox.payload["token_version"] == 3
    finally:
        db.close()
        engine.dispose()
