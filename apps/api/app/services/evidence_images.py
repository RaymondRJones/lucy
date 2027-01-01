"""Reads photo and scan uploads and turns them into printable pages."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps

PDF_TYPE = "application/pdf"
IMAGE_TYPES = {"image/jpeg", "image/png"}
# Limits Pillow to the decoders Lucy needs.
IMAGE_FORMATS = ("JPEG", "PNG")
PRINT_DPI = 200
LETTER_SIZE = (int(8.5 * PRINT_DPI), 11 * PRINT_DPI)
MARGIN = PRINT_DPI // 2


def detect_upload_type(content: bytes) -> str | None:
    """Returns a file's type from its contents, or None when it is not a readable PDF, JPG, or PNG."""
    # Readers accept a PDF header anywhere in the first 1024 bytes.
    if b"%PDF-" in content[:1024]:
        return PDF_TYPE
    try:
        with Image.open(BytesIO(content), formats=IMAGE_FORMATS) as image:
            image_type = Image.MIME[image.format or ""]
            image.verify()
    except (OSError, SyntaxError, KeyError, Image.DecompressionBombError):
        return None
    return image_type


def image_to_letter_pdf(path: Path) -> BytesIO:
    """Returns a letter-size PDF page with the image upright, centered, and inside half-inch margins."""
    with Image.open(path, formats=IMAGE_FORMATS) as source:
        image = ImageOps.exif_transpose(source).convert("RGBA")
    box = (LETTER_SIZE[0] - 2 * MARGIN, LETTER_SIZE[1] - 2 * MARGIN)
    image = ImageOps.contain(image, box)
    page = Image.new("RGB", LETTER_SIZE, "white")
    # The image is its own mask, so transparent areas print white.
    page.paste(image, ((LETTER_SIZE[0] - image.width) // 2, (LETTER_SIZE[1] - image.height) // 2), image)
    output = BytesIO()
    page.save(output, "PDF", resolution=PRINT_DPI, quality=90)
    output.seek(0)
    return output
