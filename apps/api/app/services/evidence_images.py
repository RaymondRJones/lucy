"""Reads photo and scan uploads and turns them into printable pages."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps
from pypdf import PdfReader, PdfWriter

PDF_TYPE = "application/pdf"
IMAGE_TYPES = {"image/jpeg", "image/png"}
# Limits Pillow to the decoders Lucy needs.
IMAGE_FORMATS = ("JPEG", "PNG")
# Some phones save a multi-picture JPEG under a .jpg name. Its first picture is the photo.
IMAGE_TYPE_BY_FORMAT = {"JPEG": "image/jpeg", "MPO": "image/jpeg", "PNG": "image/png"}
# Small files can expand to fill memory. These limits fit 108-megapixel phone photos and long statements.
MAX_IMAGE_PIXELS = 110_000_000
MAX_PDF_PAGES = 1_000
PRINT_DPI = 200
LETTER_SIZE = (int(8.5 * PRINT_DPI), 11 * PRINT_DPI)
MARGIN = PRINT_DPI // 2


class UploadLimitError(ValueError):
    """A readable file that is too large to process."""


def pdf_is_readable(source: Path | BytesIO, page_limit: int | None = None) -> bool:
    """Returns whether a PDF opens without a password and every page can be copied into a packet.

    Raises:
        UploadLimitError: The PDF has more pages than page_limit.
    """
    try:
        reader = PdfReader(source)
        if reader.is_encrypted and not reader.decrypt(""):
            return False
        if page_limit is not None and len(reader.pages) > page_limit:
            raise UploadLimitError(f"This PDF has more than {page_limit:,} pages. Split it into smaller files.")
        writer = PdfWriter()
        for page in reader.pages:
            writer.add_page(page)
        return len(writer.pages) > 0
    except UploadLimitError:
        raise
    except Exception:  # noqa: BLE001 - pypdf raises many types on malformed user PDFs
        return False


def detect_upload_type(content: bytes) -> str | None:
    """Returns a file's type from its contents, or None when it is not a readable PDF, JPG, or PNG.

    Raises:
        UploadLimitError: The file has too many pages or pixels.
    """
    image_limit_message = (
        f"This image is larger than {MAX_IMAGE_PIXELS // 1_000_000} megapixels. Save a smaller copy or scan at a lower resolution."
    )
    # Readers accept a PDF header anywhere in the first 1024 bytes.
    if b"%PDF-" in content[:1024]:
        return PDF_TYPE if pdf_is_readable(BytesIO(content), MAX_PDF_PAGES) else None
    try:
        with Image.open(BytesIO(content), formats=IMAGE_FORMATS) as image:
            image_type = IMAGE_TYPE_BY_FORMAT[image.format or ""]
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise UploadLimitError(image_limit_message)
            # Decodes the whole picture, which finds files that were cut short.
            image.load()
    except UploadLimitError:
        raise
    except Image.DecompressionBombError as exc:
        raise UploadLimitError(image_limit_message) from exc
    except (OSError, SyntaxError, KeyError, ValueError):
        return None
    return image_type


def image_to_letter_pdf(path: Path) -> BytesIO:
    """Returns a letter-size PDF page with the image upright, centered, and inside half-inch margins."""
    with Image.open(path, formats=IMAGE_FORMATS) as source:
        image = ImageOps.exif_transpose(source)
        if image.mode.startswith("I"):
            # Pillow clips 16-bit gray to white instead of scaling it.
            image = image.convert("I").point(lambda value: value * (1 / 256)).convert("L")
        image = image.convert("RGBA")
    box = (LETTER_SIZE[0] - 2 * MARGIN, LETTER_SIZE[1] - 2 * MARGIN)
    image = ImageOps.contain(image, box)
    page = Image.new("RGB", LETTER_SIZE, "white")
    # The image is its own mask, so transparent areas print white.
    page.paste(image, ((LETTER_SIZE[0] - image.width) // 2, (LETTER_SIZE[1] - image.height) // 2), image)
    output = BytesIO()
    page.save(output, "PDF", resolution=PRINT_DPI, quality=90)
    output.seek(0)
    return output
