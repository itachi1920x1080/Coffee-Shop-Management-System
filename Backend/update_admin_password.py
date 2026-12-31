# Register models referenced by relationships
import app.models.booking as _booking
import app.models.inventory as _inventory
import app.models.recommendation_log as _recommendation_log

from getpass import getpass

from sqlalchemy.orm import Session

from app.core.security import get_password_hash
from app.db.database import LocalSessionLocal
from app.services.sync_service import queue_sync_change
from app.models.user import User


ADMIN_EMAIL = "admin@coffeeshop.com"
MAX_PASSWORD_BYTES = 72


def _validate_password(password: str) -> None:
    if len(password) < 8:
        raise ValueError("Password must contain at least 8 characters.")
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise ValueError(
            f"Password must not exceed {MAX_PASSWORD_BYTES} UTF-8 bytes."
        )


def reset_admin_password(db: Session, new_password: str) -> User:
    _validate_password(new_password)
    user = db.query(User).filter(User.email == ADMIN_EMAIL).one_or_none()
    if user is None:
        raise LookupError(f"No user found with email {ADMIN_EMAIL}.")

    user.hashed_password = get_password_hash(new_password)
    user.token_version = int(user.token_version or 0) + 1
    queue_sync_change(db, "user", user, operation="upsert")
    db.commit()
    return user


def main() -> None:
    new_password = getpass("New admin password: ")
    confirmation = getpass("Confirm new admin password: ")
    if new_password != confirmation:
        raise SystemExit("Passwords do not match.")

    try:
        _validate_password(new_password)
    except ValueError as error:
        raise SystemExit(str(error)) from error

    db = LocalSessionLocal()
    try:
        reset_admin_password(db, new_password)
        print("Local admin password updated; the change is queued for cloud synchronization.")
        print("Existing local admin sessions have been invalidated.")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
