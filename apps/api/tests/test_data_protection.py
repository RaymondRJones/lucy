"""Regression tests for erasing deleted data, upload limits, and private validation errors."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfWriter
import pytest

from app.cli import clean_database
from app.core.config import settings
from app.db.session import engine
from app.main import app
from app.services import evidence_images

API = "/api/v1"
MARKER = "PRIVATE-MARKER-7731"


@pytest.fixture
def client():
    # Uses the real engine from app.db.session, which conftest points at a temporary file.
    with TestClient(app) as test_client:
        yield test_client


def _case(client: TestClient) -> str:
    return client.post(f"{API}/cases", json={"case_name": "Data protection"}).json()["id"]


def _database_contains(marker: str) -> bool:
    return marker.encode() in Path(engine.url.database).read_bytes()


def _pdf(pages: int) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=612, height=792)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def _png(width: int, height: int) -> bytes:
    output = BytesIO()
    Image.new("1", (width, height)).save(output, "PNG")
    return output.getvalue()


def _send(client: TestClient, content: bytes, name: str = "evidence.pdf"):
    request = client.post(f"{API}/cases/{_case(client)}/uploads/request", json={"original_filename": "evidence.pdf"}).json()
    return client.post(request["upload_url"], files={"file": (name, content)})


def test_deleting_a_case_erases_it_from_the_database_file(client):
    case_id = _case(client)
    # Long enough to need SQLite overflow pages as well.
    client.post(f"{API}/cases/{case_id}/intake/step", json={"step_key": "notes", "payload": {"note": MARKER * 1000}})
    assert _database_contains(MARKER)

    assert client.delete(f"{API}/cases/{case_id}").status_code == 200

    assert not _database_contains(MARKER)


def test_clean_database_erases_data_deleted_earlier_and_keeps_cases(client, capsys):
    case_id = _case(client)
    marker = "OLD-MARKER-5512"
    # A plain connection deletes the way Lucy did before secure_delete.
    connection = sqlite3.connect(engine.url.database)
    connection.execute("PRAGMA secure_delete=OFF")
    connection.execute("CREATE TABLE old_data (value TEXT)")
    connection.execute("INSERT INTO old_data VALUES (?)", (marker,))
    connection.commit()
    connection.execute("DROP TABLE old_data")
    connection.commit()
    connection.close()
    assert _database_contains(marker)

    assert clean_database.main() == 0

    assert not _database_contains(marker)
    assert client.get(f"{API}/cases/{case_id}").status_code == 200
    assert "Saved cases were kept" in capsys.readouterr().out


def test_clean_database_reports_a_database_in_use(client, capsys):
    blocker = sqlite3.connect(engine.url.database)
    blocker.execute("BEGIN EXCLUSIVE")
    try:
        assert clean_database.main() == 1
    finally:
        blocker.close()
    assert "Stop Lucy" in capsys.readouterr().out


def test_a_pdf_with_too_many_pages_is_rejected(client, monkeypatch):
    monkeypatch.setattr(evidence_images, "MAX_PDF_PAGES", 3)

    assert _send(client, _pdf(3)).status_code == 200
    rejected = _send(client, _pdf(4))

    assert rejected.status_code == 400
    assert "more than 3 pages" in rejected.json()["detail"]


@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
@pytest.mark.parametrize(
    ("size", "expected"),
    [
        ((12_000, 9_000), 200),
        ((11_000, 10_001), 400),
        # Pillow refuses this one before Lucy can read its size.
        ((15_000, 15_000), 400),
    ],
)
def test_image_size_limit_allows_108_megapixel_photos(client, size, expected):
    sent = _send(client, _png(*size), "photo.png")

    assert sent.status_code == expected
    if expected == 400:
        assert "110 megapixels" in sent.json()["detail"]


@pytest.mark.parametrize("name", ["b" * 300 + ".pdf", "b" * 300, "b." + "c" * 300])
def test_long_filenames_are_shortened(client, name):
    sent = _send(client, _pdf(1), name)

    assert sent.status_code == 200
    stored = sent.json()["stored_filename"]
    assert len(stored) <= 137
    assert (settings.upload_dir / stored).is_file()
    assert stored.endswith(".pdf") is name.endswith(".pdf")


@pytest.mark.parametrize(
    ("form", "payload", "secret"),
    [
        ("g1450", {"credit_card_number": "4111111111111111", "security_code": "98765"}, "4111111111111111"),
        ("g1650", {"routing_number": "021000021", "account_number": "000123456789"}, "000123456789"),
    ],
)
def test_validation_errors_do_not_repeat_payment_details(client, form, payload, secret):
    response = client.post(f"{API}/cases/{_case(client)}/{form}/generate", json=payload)

    assert response.status_code == 422
    assert secret not in response.text
    assert "98765" not in response.text
    for error in response.json()["detail"]:
        assert set(error) == {"type", "loc", "msg"}
