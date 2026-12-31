from hashlib import sha256
from io import BytesIO

import pytest
from PIL import Image

from app.services import profile_image_service


def test_profile_image_is_saved_as_square_webp(tmp_path, monkeypatch):
    image_bytes = BytesIO()
    Image.new("RGB", (320, 180), color="orange").save(image_bytes, format="PNG")
    monkeypatch.setattr(profile_image_service, "PROFILE_IMAGE_DIRECTORY", tmp_path)

    image_path = profile_image_service.save_profile_image(image_bytes.getvalue(), 23)
    filename = f"user-23-{sha256(image_bytes.getvalue()).hexdigest()[:12]}.webp"

    assert image_path == f"/uploads/profile_images/{filename}"
    with Image.open(tmp_path / filename) as result:
        assert result.format == "WEBP"
        assert result.size == (512, 512)


def test_profile_image_rejects_non_image_upload(tmp_path, monkeypatch):
    monkeypatch.setattr(profile_image_service, "PROFILE_IMAGE_DIRECTORY", tmp_path)

    with pytest.raises(ValueError, match="supported image"):
        profile_image_service.save_profile_image(b"not an image", 23)
