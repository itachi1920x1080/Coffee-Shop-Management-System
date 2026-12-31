import logging
import os
import uuid
from google import genai
from google.genai import types
from PIL import Image, UnidentifiedImageError
from io import BytesIO
from urllib.error import URLError
from sqlalchemy.orm import Session
from fastapi import HTTPException
from app.models.menu import Menu
from app.models.poster import ProductPoster

logger = logging.getLogger(__name__)

# កំណត់ Configuration សម្រាប់ Gemini API
from dotenv import load_dotenv
load_dotenv()

client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

class PosterService:
    POSTER_DIR = "uploads/posters"
    PROVIDER_TIMEOUT_SECONDS = 20
    MAX_IMAGE_BYTES = 20 * 1024 * 1024
    MAX_IMAGE_PIXELS = 25_000_000

    @staticmethod
    def ensure_directory():
        if not os.path.exists(PosterService.POSTER_DIR):
            os.makedirs(PosterService.POSTER_DIR)

    @staticmethod
    def build_prompt(menu: Menu, promotion: str, shop_name: str) -> str:
        # Focused prompt for Pollinations/Stable Diffusion
        prompt = f"A mouth-watering, ultra-realistic close-up studio shot of {menu.name}."
        prompt += f" {menu.description or 'A delicious and refreshing beverage'}."
        prompt += " High-end food photography, appetizing textures, cinematic lighting, clean minimalist background."
        if promotion:
            prompt += f" Promotional text '{promotion}' written boldly."
        return prompt

    @staticmethod
    def generate_and_save_poster(db: Session, menu_id: int, format: str, promotion: str, shop_name: str, user_id: int = None):
        menu = db.query(Menu).filter(Menu.id == menu_id).first()
        if not menu:
            raise HTTPException(status_code=404, detail="រកមិនឃើញមុខម្ហូបនេះទេ (Menu not found)")

        # ១. រៀបចំ Prompt និង Aspect Ratio តាមទំហំ (Format)
        prompt = PosterService.build_prompt(menu, promotion, shop_name)

        # កំណត់ទំហំរូបភាព (Gemini គាំទ្រ Aspect Ratio ដូចជា 1:1, 3:4, 16:9, 9:16)
        aspect_ratio_map = {
            "square": "1:1",
            "portrait": "3:4",
            "story": "9:16"
        }
        selected_ratio = aspect_ratio_map.get(format, "1:1")

        PosterService.ensure_directory()
        filename = f"{menu.name.lower().replace(' ', '-')}-{uuid.uuid4().hex[:8]}.png"
        file_path = os.path.join(PosterService.POSTER_DIR, filename)

        try:
            # Reverting back to Pollinations AI because Imagen 3 is not available on this API key.
            import urllib.request
            import urllib.parse
            import PIL.ImageDraw as ImageDraw
            import PIL.ImageFont as ImageFont

            # Improve prompt to prevent generating soup bowls for drinks
            better_prompt = f"High-end cafe photography, a beautiful cup of {menu.name}. {menu.description or 'A refreshing beverage'}. Appetizing, cinematic lighting, minimalist background."
            encoded_prompt = urllib.parse.quote(better_prompt)
            width, height = 1080, 1080
            if selected_ratio == "3:4":
                width, height = 1080, 1440
            elif selected_ratio == "9:16":
                width, height = 1080, 1920

            image_url = f"https://image.pollinations.ai/prompt/{encoded_prompt}?width={width}&height={height}&nologo=true"

            req = urllib.request.Request(image_url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(
                req,
                timeout=PosterService.PROVIDER_TIMEOUT_SECONDS,
            ) as response:
                image_data = response.read(PosterService.MAX_IMAGE_BYTES + 1)
            if len(image_data) > PosterService.MAX_IMAGE_BYTES:
                raise ValueError("The generated image exceeds the allowed size.")

            with Image.open(BytesIO(image_data)) as source_image:
                if source_image.width * source_image.height > PosterService.MAX_IMAGE_PIXELS:
                    raise ValueError("The generated image dimensions are too large.")
                image = source_image.convert("RGBA" if promotion else "RGB")

            # Add promotional text overlay if provided
            if promotion:
                draw = ImageDraw.Draw(image)
                # Fallback to default font since we might not have a TTF file
                try:
                    font = ImageFont.truetype("arial.ttf", 60)
                except IOError:
                    font = ImageFont.load_default()

                # Draw a dark semi-transparent rectangle at the bottom for text
                overlay = Image.new('RGBA', image.size, (0,0,0,0))
                overlay_draw = ImageDraw.Draw(overlay)
                overlay_draw.rectangle(((0, height - 200), (width, height)), fill=(0, 0, 0, 150))
                image = Image.alpha_composite(image.convert('RGBA'), overlay)

                draw = ImageDraw.Draw(image)
                # Try to center the text manually
                text_x = 50
                text_y = height - 120
                draw.text((text_x, text_y), promotion, fill=(255, 255, 255), font=font)

            image.convert('RGB').save(file_path, format="PNG")

        except (
            URLError,
            TimeoutError,
            OSError,
            ValueError,
            Image.DecompressionBombError,
            UnidentifiedImageError,
        ) as error:
            logger.exception("Poster image generation failed.")
            try:
                os.remove(file_path)
            except FileNotFoundError:
                pass
            except OSError:
                logger.exception("Could not remove the incomplete poster image.")
            raise HTTPException(
                status_code=502,
                detail="Poster image generation failed. Please try again later.",
            ) from error

        # ៤. កត់ត្រាចូល Database
        clean_poster_path = f"/{file_path.replace(os.sep, '/')}"
        new_poster = ProductPoster(
            menu_id=menu.id,
            poster_path=clean_poster_path,
            format=format,
            prompt_used=prompt,
            created_by=user_id
        )
        db.add(new_poster)
        db.commit()
        db.refresh(new_poster)

        return {
            "id": new_poster.id,
            "menu_id": menu.id,
            "product_name": menu.name,
            "poster_path": new_poster.poster_path,
            "poster_url": new_poster.poster_path,
            "status": "generated"
        }
