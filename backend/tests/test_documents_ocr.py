"""process_ocr: what is stored for each upload, and what reaches the analysis.
The database session and Tesseract are replaced; PDFs and images are real files."""
import asyncio
from types import SimpleNamespace

import pymupdf
import pytesseract
import pytest
from PIL import Image

from routers import documents
from services.ocr_service import get_ocr_languages


class FakeSession:
    """Stands in for the database session: its only document is the one being processed."""

    def __init__(self, document):
        self.document = document

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return None

    async def execute(self, query):
        return SimpleNamespace(scalars=lambda: SimpleNamespace(first=lambda: self.document))

    async def commit(self):
        return None


@pytest.fixture
def process(monkeypatch):
    """Run process_ocr on a file and return the document it filled in."""

    def run(path):
        document = SimpleNamespace(ocr_content=None, ai_metadata=None)
        monkeypatch.setattr(documents, "AsyncSessionLocal", lambda: FakeSession(document))
        asyncio.run(documents.process_ocr(1, str(path)))
        return document

    return run


@pytest.fixture
def no_tesseract(monkeypatch):
    def not_found():
        raise pytesseract.TesseractNotFoundError()

    monkeypatch.setattr(pytesseract, "get_tesseract_version", not_found)


@pytest.fixture
def tesseract(monkeypatch):
    """Tesseract that "reads" the given texts, one per image, and records the images it received."""

    def install(*texts):
        received, remaining = [], list(texts)

        def image_to_string(image, lang, config):
            received.append(SimpleNamespace(mode=image.mode, size=image.size))
            return remaining.pop(0)

        monkeypatch.setattr(pytesseract, "get_tesseract_version", lambda: "5.5.0")
        monkeypatch.setattr(pytesseract, "get_languages", lambda: ["eng", "ind", "osd"])
        monkeypatch.setattr(pytesseract, "image_to_string", image_to_string)
        get_ocr_languages.cache_clear()
        return received

    return install


def save_image(path):
    Image.new("RGB", (1200, 40), "white").save(path)
    return path


def save_pdf(path, *page_texts, width=595, height=842):
    """A PDF with one page per text. A page with an empty text has no text layer, like a scan."""
    with pymupdf.open() as pdf:
        for text in page_texts:
            pdf.new_page(width=width, height=height).insert_text((72, 72), text)
        pdf.save(path)
    return path


# --- placeholder messages: stored, never analyzed ---

def test_image_without_tesseract_is_not_analyzed(process, no_tesseract, tmp_path):
    document = process(save_image(tmp_path / "photo.png"))
    assert document.ocr_content == (
        "[OCR Warning] Tesseract-OCR is not installed or not in PATH. Please install it to enable image OCR."
    )
    assert document.ai_metadata is None


def test_scanned_pdf_without_tesseract_is_not_analyzed(process, no_tesseract, tmp_path):
    document = process(save_pdf(tmp_path / "scan.pdf", ""))
    assert document.ocr_content == (
        "[OCR Info] No text layer found in PDF. Scanned PDF OCR requires Tesseract."
    )
    assert document.ai_metadata is None


def test_unsupported_file_type_is_not_analyzed(process, tmp_path):
    document = process(tmp_path / "notes.docx")
    assert document.ocr_content == "File type .docx not supported for automatic text extraction."
    assert document.ai_metadata is None


def test_image_without_readable_text_is_not_analyzed(process, tesseract, tmp_path):
    tesseract("\x0c")
    document = process(save_image(tmp_path / "blank.png"))
    assert document.ocr_content == "[OCR Info] No text could be extracted."
    assert document.ai_metadata is None


# --- real text: stored and analyzed ---

def test_image_text_is_stored_and_analyzed(process, tesseract, tmp_path):
    received = tesseract("Kembali Rp. 5.000\n\x0c")
    document = process(save_image(tmp_path / "receipt.png"))
    assert document.ocr_content == "Kembali Rp. 5.000"
    assert document.ai_metadata["summary"] == "Kembali Rp. 5.000"
    assert [image.mode for image in received] == ["L"]


def test_pdf_text_layer_is_stored_and_analyzed(process, tmp_path):
    document = process(save_pdf(tmp_path / "letter.pdf", "Dengan hormat"))
    assert document.ocr_content == "Dengan hormat"
    assert document.ai_metadata["summary"] == "Dengan hormat"


def test_scanned_pdf_pages_are_read_at_300_dpi_in_grayscale(process, tesseract, tmp_path):
    received = tesseract("Halaman satu\n\x0c", "Halaman dua\n\x0c")
    document = process(save_pdf(tmp_path / "scan.pdf", "", ""))

    assert document.ocr_content == "Halaman satu\nHalaman dua"
    assert document.ai_metadata["summary"] == "Halaman satu\nHalaman dua"
    assert [image.mode for image in received] == ["L", "L"]
    for image in received:
        assert image.size == pytest.approx((2480, 3508), abs=2)  # A4 at 300 DPI


def test_oversized_pdf_page_is_rendered_at_a_lower_resolution(process, tesseract, tmp_path):
    # A 12 MP phone photo saved with 1 pixel = 1 point: 300 DPI would make it a 212 MP image.
    received = tesseract("Rp. 50.000.000")
    process(save_pdf(tmp_path / "photo.pdf", "", width=3024, height=4032))

    [image] = received
    assert 12_000_000 < image.size[0] * image.size[1] <= 25_100_000
    assert image.size[1] / image.size[0] == pytest.approx(4032 / 3024, abs=0.01)
