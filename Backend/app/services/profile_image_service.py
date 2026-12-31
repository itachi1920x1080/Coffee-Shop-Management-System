from hashlib import sha256
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps


PROFILE_IMAGE_DIRECTORY = Path("uploads/profile_images")
MAX_PROFILE_IMAGE_BYTES = 5 * 1024 * 1024
PROFILE_IMAGE_SIZE = 512


def save_profile_image(image_bytes: bytes, user_id: int) -> str:
    if not image_bytes or len(image_bytes) > MAX_PROFILE_IMAGE_BYTES:
        raise ValueError("Upload a valid profile image smaller than 5 MB.")

    try:
        with Image.open(BytesIO(image_bytes)) as source:
            source.load()
            if source.width < 64 or source.height < 64:
                raise ValueError("Profile images must be at least 64 by 64 pixels.")
            image = ImageOps.fit(
                source.convert("RGB"),
                (PROFILE_IMAGE_SIZE, PROFILE_IMAGE_SIZE),
                method=Image.Resampling.LANCZOS,
            )
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError("The uploaded file is not a supported image.") from error

    PROFILE_IMAGE_DIRECTORY.mkdir(parents=True, exist_ok=True)
    image_digest = sha256(image_bytes).hexdigest()[:12]
    filename = f"user-{user_id}-{image_digest}.webp"
    target = PROFILE_IMAGE_DIRECTORY / filename
    temporary = target.with_suffix(".tmp.webp")
    image.save(temporary, format="WEBP", quality=82, method=6)
    temporary.replace(target)
    return f"/uploads/profile_images/{filename}"
