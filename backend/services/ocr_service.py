"""OCR: image preparation, Tesseract settings and text recognition.

Must not import the database or the models, so that it can be used and tested on its own.
"""
import logging
import os
from functools import lru_cache

import pytesseract
from PIL import Image, ImageOps

logger = logging.getLogger(__name__)

# Tesseract misreads small photos: images narrower than MIN_WIDTH pixels are enlarged to it.
MIN_WIDTH = 1200
MAX_UPSCALE = 4.0
MAX_SIDE = 5000


def prepare_image_for_ocr(img: Image.Image) -> Image.Image:
    """Return the image upright, in high-contrast grayscale, and enlarged if it is small."""
    img = ImageOps.exif_transpose(img)

    if img.has_transparency_data:
        img = img.convert("RGBA")
        img = Image.alpha_composite(Image.new("RGBA", img.size, "white"), img)
    elif img.mode.startswith("I;16"):
        # convert("L") clips 16-bit values instead of scaling them: a scan would turn blank.
        img = img.convert("I").point(lambda value: value / 257)
    img = ImageOps.autocontrast(img.convert("L"))

    scale = min(MAX_UPSCALE, MIN_WIDTH / img.width, MAX_SIDE / max(img.size))
    if scale > 1:
        size = (round(img.width * scale), round(img.height * scale))
        img = img.resize(size, Image.Resampling.LANCZOS)
    return img


@lru_cache
def get_ocr_languages() -> str:
    """Return the languages of OCR_LANGS that Tesseract has installed, for example "ind+eng".

    Missing languages are skipped, because a manual install on Windows usually has English only.
    Cached: asking Tesseract starts a process, and the warning should appear only once.
    """
    setting = os.getenv("OCR_LANGS", "").strip() or "ind+eng"
    requested = [language.strip() for language in setting.split("+") if language.strip()]
    installed = pytesseract.get_languages()
    missing = [language for language in requested if language not in installed]
    languages = "+".join(language for language in requested if language in installed) or "eng"
    if missing:
        logger.warning("Tesseract has no data for: %s. OCR uses: %s", ", ".join(missing), languages)
    return languages


def build_tesseract_config() -> str:
    """Return the "--psm" option for OCR_PSM, or "" to keep Tesseract's default."""
    psm = os.getenv("OCR_PSM", "").strip()
    if not psm:
        return ""
    if psm.isdecimal() and int(psm) <= 13:
        return f"--psm {int(psm)}"
    logger.warning("Ignoring OCR_PSM=%s: it must be an integer from 0 to 13", psm)
    return ""


def image_to_text(img: Image.Image) -> str:
    """Return the text that Tesseract reads in the image."""
    text = pytesseract.image_to_string(
        prepare_image_for_ocr(img),
        lang=get_ocr_languages(),
        config=build_tesseract_config(),
    )
    return text.strip()
