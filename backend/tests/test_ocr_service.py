"""OCR image preparation and Tesseract settings. Tesseract itself is not needed: it is mocked."""
import io

import pytesseract
import pytest
from PIL import Image

from services.ocr_service import (
    build_tesseract_config,
    get_ocr_languages,
    get_psm_option,
    image_to_text,
    prepare_image_for_ocr,
)


@pytest.fixture(autouse=True)
def default_settings(monkeypatch):
    """Every test starts with no OCR settings, empty caches and a full Tesseract install."""
    monkeypatch.delenv("OCR_LANGS", raising=False)
    monkeypatch.delenv("OCR_PSM", raising=False)
    monkeypatch.setattr(pytesseract, "get_languages", lambda: ["eng", "ind", "osd"])
    get_ocr_languages.cache_clear()
    get_psm_option.cache_clear()


def save_and_reopen(img, file_format, **options):
    """What the app receives: an image file, not an image built in memory."""
    buffer = io.BytesIO()
    img.save(buffer, file_format, **options)
    return Image.open(buffer)


# --- prepare_image_for_ocr ---

@pytest.mark.parametrize("size, expected", [
    ((387, 516), (1200, 1600)),    # small photo: enlarged to 1200 px wide, same proportions
    ((562, 562), (1200, 1200)),    # 562 * (1200 / 562) is 1199.99...: must not become 1199
    ((100, 100), (400, 400)),      # never enlarged more than 4x
    ((300, 3000), (500, 5000)),    # never enlarged beyond 5000 px on the longest side
    ((2000, 2600), (2000, 2600)),  # already wide enough
    ((800, 6000), (800, 6000)),    # never scaled down
])
def test_small_images_are_enlarged_within_limits(size, expected):
    assert prepare_image_for_ocr(Image.new("RGB", size, "white")).size == expected


@pytest.mark.parametrize("mode", ["1", "L", "P", "RGB", "RGBA", "CMYK", "I;16"])
def test_result_is_grayscale(mode):
    assert prepare_image_for_ocr(Image.new(mode, (1200, 10))).mode == "L"


@pytest.mark.parametrize("mode", ["RGBA", "LA", "P"])
def test_transparent_background_becomes_white(mode):
    # Left half: opaque black. Right half: transparent, and black underneath.
    if mode == "P":
        img = Image.new("P", (1200, 10), 0)
        img.putpalette([0, 0, 0, 0, 0, 0])
        img.paste(1, (0, 0, 600, 10))
        img = save_and_reopen(img, "PNG", transparency=0)
    else:
        img = Image.new("RGBA", (1200, 10), (0, 0, 0, 0))
        img.paste((0, 0, 0, 255), (0, 0, 600, 10))
        img = save_and_reopen(img.convert(mode), "PNG")
    assert img.mode == mode

    prepared = prepare_image_for_ocr(img)

    assert (prepared.getpixel((0, 5)), prepared.getpixel((1199, 5))) == (0, 255)


def test_faint_text_gets_full_contrast():
    img = Image.new("L", (1200, 10), 150)
    img.paste(100, (0, 0, 600, 10))
    assert prepare_image_for_ocr(img).getextrema() == (0, 255)


@pytest.mark.parametrize("file_format", ["PNG", "TIFF"])
def test_16_bit_scan_keeps_its_text(file_format):
    # Pillow clips 16-bit values to 255 when it converts to "L": ink and paper would both be white.
    img = Image.new("I;16", (1200, 10), 60000)
    img.paste(10000, (0, 0, 600, 10))

    prepared = prepare_image_for_ocr(save_and_reopen(img, file_format))

    ink_and_paper = (prepared.getpixel((0, 5)), prepared.getpixel((1199, 5)))
    assert ink_and_paper == pytest.approx((0, 255), abs=1)  # autocontrast rounds down


def test_photo_is_turned_upright():
    exif = Image.Exif()
    exif[0x0112] = 6  # orientation tag: the camera was held sideways
    photo = save_and_reopen(Image.new("RGB", (2000, 1300)), "JPEG", exif=exif)
    assert prepare_image_for_ocr(photo).size == (1300, 2000)


# --- get_ocr_languages ---

@pytest.mark.parametrize("setting, expected", [
    (None, "ind+eng"),
    ("", "ind+eng"),  # same as docker-compose.yml, where an empty value means the default
    ("eng", "eng"),
    ("eng+ind", "eng+ind"),
    (" ind + eng ", "ind+eng"),
])
def test_installed_languages_are_used_as_configured(monkeypatch, caplog, setting, expected):
    if setting is not None:
        monkeypatch.setenv("OCR_LANGS", setting)
    assert get_ocr_languages() == expected
    assert caplog.records == []


@pytest.mark.parametrize("setting, missing", [
    ("ind+eng", ["ind"]),         # usual manual install on Windows: English only
    ("ind", ["ind"]),             # nothing left: English is the fallback
    ("fra+deu", ["fra", "deu"]),
])
def test_missing_languages_fall_back_to_english_with_one_warning(monkeypatch, caplog, setting, missing):
    monkeypatch.setenv("OCR_LANGS", setting)
    monkeypatch.setattr(pytesseract, "get_languages", lambda: ["eng", "osd"])

    assert get_ocr_languages() == "eng"

    [warning] = caplog.records
    assert warning.levelname == "WARNING"
    assert all(language in warning.getMessage() for language in missing)


def test_languages_are_looked_up_and_reported_only_once(monkeypatch, caplog):
    lookups = []

    def list_languages():
        lookups.append("tesseract --list-langs")
        return ["eng"]

    monkeypatch.setattr(pytesseract, "get_languages", list_languages)
    assert [get_ocr_languages(), get_ocr_languages()] == ["eng", "eng"]
    assert len(lookups) == 1
    assert len(caplog.records) == 1


# --- build_tesseract_config ---

@pytest.mark.parametrize("setting, expected", [
    (None, ""),
    ("", ""),
    ("1", "--psm 1"),
    ("3", "--psm 3"),
    ("6", "--psm 6"),
    ("13", "--psm 13"),
])
def test_page_segmentation_mode(monkeypatch, caplog, setting, expected):
    if setting is not None:
        monkeypatch.setenv("OCR_PSM", setting)
    assert build_tesseract_config() == expected
    assert caplog.records == []


# Tesseract knows modes 0 and 2, but they return no text.
@pytest.mark.parametrize("setting", ["0", "2", "14", "-1", "6.5", "auto", "6 -l eng"])
def test_unusable_page_segmentation_mode_is_ignored_with_one_warning(monkeypatch, caplog, setting):
    monkeypatch.setenv("OCR_PSM", setting)
    pages = [build_tesseract_config(), build_tesseract_config()]
    assert pages == ["", ""]
    [warning] = caplog.records  # one for the setting, not one for every page
    assert warning.levelname == "WARNING"
    assert f"OCR_PSM={setting}" in warning.getMessage()


# --- image_to_text ---

def test_tesseract_gets_the_prepared_image_and_the_settings(monkeypatch):
    calls = []

    def image_to_string(image, lang, config):
        calls.append((image.mode, image.size, lang, config))
        return "\nSubtotal Rp. 50.000.000\n\x0c"  # Tesseract ends every page with a form feed

    monkeypatch.setattr(pytesseract, "image_to_string", image_to_string)
    monkeypatch.setenv("OCR_PSM", "6")

    assert image_to_text(Image.new("RGB", (387, 516), "white")) == "Subtotal Rp. 50.000.000"
    assert calls == [("L", (1200, 1600), "ind+eng", "--psm 6")]
