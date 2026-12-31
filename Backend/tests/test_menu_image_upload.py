from io import BytesIO

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy.exc import OperationalError

from app.api.routes import menu as menu_route


class FakeSession:
    def __init__(self):
        self.rolled_back = False

    def rollback(self):
        self.rolled_back = True


def test_upload_reports_retryable_database_disconnect(monkeypatch):
    session = FakeSession()
    menu = type("Menu", (), {"id": 42})()
    monkeypatch.setattr(menu_route.crud_menu, "get_menu", lambda db, menu_id: menu)
    monkeypatch.setattr(
        menu_route,
        "save_uploaded_product_image",
        lambda image_bytes, file_stem: "/uploads/images/menu-42.webp",
    )

    def fail_update(*args, **kwargs):
        raise OperationalError("UPDATE menu", {}, RuntimeError("connection closed"))

    monkeypatch.setattr(menu_route.crud_menu, "update_menu_image", fail_update)
    uploaded_file = UploadFile(filename="latte.png", file=BytesIO(b"image"))

    with pytest.raises(HTTPException) as error:
        menu_route.upload_menu_image(
            menu_id=42,
            file=uploaded_file,
            db=session,
            current_user=None,
        )

    assert error.value.status_code == 503
    assert "retry the upload" in error.value.detail.lower()
    assert session.rolled_back
