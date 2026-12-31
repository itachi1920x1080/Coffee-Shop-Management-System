from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import update_admin_password
from app.core.security import get_password_hash, verify_password
from app.models.user import User
from app.models.sync import SyncOutbox


def _admin_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    User.__table__.create(engine)
    SyncOutbox.__table__.create(engine)
    db = Session(engine)
    db.add(
        User(
            username="admin",
            email=update_admin_password.ADMIN_EMAIL,
            hashed_password=get_password_hash("old-password"),
            role="admin",
        )
    )
    db.commit()
    return engine, db


def test_admin_password_reset_prompts_without_printing_password_and_revokes_sessions(
    monkeypatch,
    capsys,
):
    engine, db = _admin_session()
    answers = iter(["new-private-password", "new-private-password"])
    monkeypatch.setattr(update_admin_password, "getpass", lambda _prompt: next(answers))
    monkeypatch.setattr(update_admin_password, "LocalSessionLocal", lambda: db)

    try:
        update_admin_password.main()

        output = capsys.readouterr().out
        updated_user = db.query(User).filter(User.email == update_admin_password.ADMIN_EMAIL).one()
        assert "new-private-password" not in output
        assert verify_password("new-private-password", updated_user.hashed_password)
        assert updated_user.token_version == 1
        outbox = db.query(SyncOutbox).filter(SyncOutbox.entity_type == "user").one()
        assert outbox.status == "pending"
        assert verify_password("new-private-password", outbox.payload["hashed_password"])
    finally:
        db.close()
        engine.dispose()


def test_admin_password_reset_rejects_mismatched_confirmation_without_opening_database(
    monkeypatch,
):
    answers = iter(["new-private-password", "different-password"])
    monkeypatch.setattr(update_admin_password, "getpass", lambda _prompt: next(answers))

    def unexpected_session():
        raise AssertionError("Database must not be opened.")

    monkeypatch.setattr(update_admin_password,     "LocalSessionLocal", unexpected_session)

    try:
        update_admin_password.main()
    except SystemExit as error:
        assert str(error) == "Passwords do not match."
    else:
        raise AssertionError("Mismatched password confirmation should exit.")


def test_admin_password_reset_rejects_short_password_before_opening_database(monkeypatch):
    answers = iter(["short", "short"])
    monkeypatch.setattr(update_admin_password, "getpass", lambda _prompt: next(answers))

    def unexpected_session():
        raise AssertionError("Database must not be opened.")

    monkeypatch.setattr(update_admin_password, "LocalSessionLocal", unexpected_session)

    try:
        update_admin_password.main()
    except SystemExit as error:
        assert str(error) == "Password must contain at least 8 characters."
    else:
        raise AssertionError("Short password should exit.")
