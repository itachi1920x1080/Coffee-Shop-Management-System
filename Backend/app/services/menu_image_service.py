import hashlib
import re
from io import BytesIO
from pathlib import Path
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from PIL import Image, ImageOps


IMAGE_DIRECTORY = Path("uploads/images")
IMAGE_SIZE = 640
MAX_IMAGE_BYTES = 10 * 1024 * 1024


def _safe_stem(value: str) -> str:
    stem = re.sub(r"[^a-zA-Z0-9_-]+", "-", value).strip("-").lower()
    if not stem:
        raise ValueError("Image filename must contain letters or numbers.")
    return stem[:80]


def generate_product_image(
    name: str,
    description: str | None = None,
    file_stem: str | None = None,
) -> str:
    prompt = (
        f"Photorealistic square cafe menu product photograph of {name}. "
        f"Food details: {description or name}. Show one appetizing product, "
        "natural cafe lighting, clean warm tabletop, no labels, no text, no collage."
    )
    seed = int(hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:8], 16)
    filename = f"{_safe_stem(file_stem or name)}-{seed:08x}.webp"
    target = IMAGE_DIRECTORY / filename
    if target.exists():
        return f"/uploads/images/{filename}"

    url = (
        f"https://image.pollinations.ai/prompt/{quote(prompt, safe='')}?"
        + urlencode(
            {
                "width": IMAGE_SIZE,
                "height": IMAGE_SIZE,
                "seed": seed,
                "nologo": "true",
            }
        )
    )
    request = Request(url, headers={"User-Agent": "CoffeeShopMenuImageSeeder/1.0"})

    try:
        with urlopen(request, timeout=60) as response:
            content_type = response.headers.get("Content-Type", "")
            if not content_type.startswith("image/"):
                raise ValueError(f"Image provider returned unsupported content type: {content_type}")
            image_bytes = response.read(MAX_IMAGE_BYTES + 1)
        if len(image_bytes) > MAX_IMAGE_BYTES:
            raise ValueError("Generated product image exceeds the 10 MB limit.")

        with Image.open(BytesIO(image_bytes)) as source:
            source.load()
            if source.width < 256 or source.height < 256:
                raise ValueError("Generated product image resolution is too small.")
            cropped = source.crop((0, 0, source.width, max(1, int(source.height * 0.92))))
            image = ImageOps.fit(
                cropped.convert("RGB"),
                (IMAGE_SIZE, IMAGE_SIZE),
                method=Image.Resampling.LANCZOS,
            )

        IMAGE_DIRECTORY.mkdir(parents=True, exist_ok=True)
        image.save(target, format="WEBP", quality=82, method=6)
    except Exception as error:
        target.unlink(missing_ok=True)
        raise RuntimeError(f"Could not generate an image for {name!r}.") from error

    return f"/uploads/images/{filename}"


def save_uploaded_product_image(image_bytes: bytes, file_stem: str) -> str:
    if not image_bytes or len(image_bytes) > MAX_IMAGE_BYTES:
        raise ValueError("Upload a valid image smaller than 10 MB.")

    try:
        with Image.open(BytesIO(image_bytes)) as source:
            source.load()
            if source.width < 64 or source.height < 64:
                raise ValueError("Product images must be at least 64 by 64 pixels.")
            image = ImageOps.fit(
                source.convert("RGB"),
                (IMAGE_SIZE, IMAGE_SIZE),
                method=Image.Resampling.LANCZOS,
            )
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError("The uploaded file is not a supported image.") from error

    filename = f"{_safe_stem(file_stem)}.webp"
    target = IMAGE_DIRECTORY / filename
    IMAGE_DIRECTORY.mkdir(parents=True, exist_ok=True)
    image.save(target, format="WEBP", quality=82, method=6)
    return f"/uploads/images/{filename}"
