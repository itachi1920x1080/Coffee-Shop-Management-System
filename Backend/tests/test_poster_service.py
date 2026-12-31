from types import SimpleNamespace
from unittest.mock import Mock
import urllib.request

import pytest
from fastapi import HTTPException

from app.services.poster_service import PosterService


@pytest.fixture
def poster_setup(tmp_path, monkeypatch):
    monkeypatch.setattr(PosterService, "POSTER_DIR", str(tmp_path))
    monkeypatch.setattr(PosterService, "ensure_directory", lambda: None)
    db = Mock()
    db.query.return_value.filter.return_value.first.return_value = SimpleNamespace(
        id=7,
        name="Latte",
        description="Milk coffee",
    )
    return db, tmp_path


def test_poster_generation_timeout_is_reported_without_persisting(
    poster_setup,
    monkeypatch,
):
    db, poster_dir = poster_setup
    requested_timeouts = []

    def timeout_request(_request, timeout):
        requested_timeouts.append(timeout)
        raise TimeoutError("provider timeout")

    monkeypatch.setattr(urllib.request, "urlopen", timeout_request)

    with pytest.raises(HTTPException) as error:
        PosterService.generate_and_save_poster(
            db=db,
            menu_id=7,
            format="square",
            promotion="",
            shop_name="Cafe",
        )

    assert error.value.status_code == 502
    assert requested_timeouts == [PosterService.PROVIDER_TIMEOUT_SECONDS]
    db.add.assert_not_called()
    assert list(poster_dir.iterdir()) == []


def test_poster_generation_rejects_oversized_provider_response(
    poster_setup,
    monkeypatch,
):
    db, poster_dir = poster_setup
    monkeypatch.setattr(PosterService, "MAX_IMAGE_BYTES", 4)

    class OversizedResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self, size):
            return b"x" * size

    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda _request, timeout: OversizedResponse(),
    )

    with pytest.raises(HTTPException) as error:
        PosterService.generate_and_save_poster(
            db=db,
            menu_id=7,
            format="square",
            promotion="",
            shop_name="Cafe",
        )

    assert error.value.status_code == 502
    db.add.assert_not_called()
    assert list(poster_dir.iterdir()) == []
