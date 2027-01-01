"""Regression tests for uploads, review refresh, readiness, and deletion through the API."""

from __future__ import annotations

from datetime import date
from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader, PdfWriter
import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.cli.seed_happy_path import (
    UPLOADS,
    _create_case,
    _seed_base_intake,
    _seed_uploads,
    sample_answers,
    seed_i485,
    seed_supplemental_form,
)
from app.core.config import settings
from app.db.session import get_session
from app.main import app
from app.models.entities import AuditLog, CaseRecord, MarriageRecord, UploadedDocument
from app.services import form_readiness
from app.services import uploads as uploads_service
from app.services.case_removal import CASE_TABLES
from app.services.checklist import generate_checklist
from app.services.g1450 import validate_g1450_payload
from app.services.i485 import save_i485_page_answers
from app.services.packet_assembly import PAYMENT_DETAILS_WARNING, assemble_packet_pdf
from app.services.qa import run_qa

API = "/api/v1"
ELIGIBLE_INTAKE = {
    "beneficiary_first_name": "Maria",
    "beneficiary_last_name": "Garcia Lopez",
    "petitioner_first_name": "Ana",
    "petitioner_last_name": "Ruiz Mora",
    "beneficiary_entered_us_legally": True,
    "beneficiary_location": "usa",
    "marriage_date": "2025-05-01",
    "i130_filing_status": "pending",
}
CARD = {
    "cardholder_name": "Ana Ruiz Mora",
    "credit_card_type": "Visa",
    "credit_card_number": "4111 1111 1111 1111",
    "expiration_month": "1",
    "expiration_year": "2090",
    "security_code": "123",
    "billing_address": {"street_1": "1 Main St", "city": "Oakland", "state": "CA", "postal_code": "94612"},
}


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    (tmp_path / "uploads").mkdir()
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    with Session(engine) as database_session:
        yield database_session


@pytest.fixture
def client(session: Session):
    def override_get_session():
        yield session

    app.dependency_overrides[get_session] = override_get_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def _pdf_bytes() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def _image_bytes(image_format: str, size: tuple[int, int] = (400, 200)) -> bytes:
    output = BytesIO()
    Image.new("RGB", size, "red").save(output, image_format)
    return output.getvalue()


def _case(client: TestClient) -> str:
    case_id = client.post(f"{API}/cases", json={"case_name": "Workflow case"}).json()["id"]
    saved = client.post(f"{API}/cases/{case_id}/intake/step", json={"step_key": "baseline", "payload": ELIGIBLE_INTAKE})
    assert saved.status_code == 200
    client.post(f"{API}/cases/{case_id}/checklist/generate")
    return case_id


def _send(client: TestClient, case_id: str, code: str, content: bytes, name: str, mime: str = "application/pdf"):
    request = client.post(
        f"{API}/cases/{case_id}/uploads/request",
        json={"checklist_item_code": code, "original_filename": name, "mime_type": mime},
    ).json()
    return request["upload_id"], client.post(request_url(request), files={"file": (name, content, mime)})


def request_url(request: dict) -> str:
    return request["upload_url"]


def _upload(client: TestClient, case_id: str, code: str, content: bytes, name: str, **confirm) -> str:
    upload_id, sent = _send(client, case_id, code, content, name)
    assert sent.status_code == 200, sent.text
    confirmed = client.post(f"{API}/uploads/{upload_id}/confirm", json={"document_type": code, **confirm})
    assert confirmed.status_code == 200, confirmed.text
    return upload_id


def _item_status(client: TestClient, case_id: str, code: str) -> str:
    items = client.get(f"{API}/cases/{case_id}/checklist").json()["items"]
    return next(item["completion_status"] for item in items if item["code"] == code)


def _issue_codes(client: TestClient, case_id: str) -> set[str]:
    return {issue["code"] for issue in client.get(f"{API}/cases/{case_id}/qa").json()["issues"]}


@pytest.mark.parametrize("image_format", ["JPEG", "PNG"])
def test_image_evidence_prints_as_a_letter_page(client, session, tmp_path, image_format):
    case_id = _case(client)
    _upload(client, case_id, "marriage_certificate", _image_bytes(image_format), f"certificate.{image_format.lower()}")

    packet = client.post(f"{API}/cases/{case_id}/packet-assembly/generate", json={"state_code": "TX"}).json()

    document = next(item for item in packet["included_documents"] if item["checklist_item_code"] == "marriage_certificate")
    assert document["page_count"] == 1
    start = 0
    for item in packet["included_documents"]:
        if item is document:
            break
        start += item["page_count"]
    page = PdfReader(packet["generated_pdf"]).pages[start]
    assert [round(float(value)) for value in page.mediabox[2:]] == [612, 792]


def test_image_orientation_and_transparency_survive_printing(tmp_path):
    from app.services.evidence_images import image_to_letter_pdf

    path = tmp_path / "photo.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6
    Image.new("RGB", (400, 200), "blue").save(path, exif=exif)
    embedded = PdfReader(image_to_letter_pdf(path)).pages[0].images[0].image.convert("RGB")
    # Rotated upright the photo is tall, so it reaches the top margin but not the sides.
    assert embedded.getpixel((embedded.width // 2, 120))[2] > 200
    assert embedded.getpixel((120, embedded.height // 2)) > (240, 240, 240)

    clear = tmp_path / "clear.png"
    Image.new("RGBA", (200, 200), (0, 0, 0, 0)).save(clear)
    embedded = PdfReader(image_to_letter_pdf(clear)).pages[0].images[0].image.convert("RGB")
    assert embedded.getpixel((embedded.width // 2, embedded.height // 2)) > (240, 240, 240)


def test_upload_type_comes_from_the_file_contents(client, session):
    case_id = _case(client)

    upload_id, rejected = _send(client, case_id, "joint_lease", b"not a pdf", "lease.pdf")
    assert rejected.status_code == 400
    assert "not a readable PDF" in rejected.json()["detail"]
    assert client.post(f"{API}/uploads/{upload_id}/confirm", json={}).status_code == 400

    _, accepted = _send(client, case_id, "joint_lease", _image_bytes("PNG"), "lease.pdf")
    assert accepted.json()["mime_type"] == "image/png"


def test_replacing_a_file_removes_the_earlier_one(client, session, tmp_path):
    case_id = _case(client)
    _upload(client, case_id, "marriage_certificate", _pdf_bytes(), "wrong.pdf")
    _upload(client, case_id, "joint_lease", _pdf_bytes(), "lease.pdf")
    _upload(client, case_id, "marriage_certificate", _pdf_bytes(), "right.pdf", replace_existing=True)
    _upload(client, case_id, "joint_lease", _pdf_bytes(), "lease-page-2.pdf")

    names = {upload["original_filename"] for upload in client.get(f"{API}/cases/{case_id}/uploads").json()}
    assert names == {"right.pdf", "lease.pdf", "lease-page-2.pdf"}
    assert len(list((tmp_path / "uploads").iterdir())) == 3


def test_file_changes_refresh_the_checklist_and_review(client, session):
    case_id = _case(client)
    client.post(f"{API}/cases/{case_id}/qa/run")
    assert "missing_marriage_certificate" in _issue_codes(client, case_id)

    upload_id = _upload(client, case_id, "marriage_certificate", _pdf_bytes(), "certificate.pdf")
    assert _item_status(client, case_id, "marriage_certificate") == "uploaded"
    assert "missing_marriage_certificate" not in _issue_codes(client, case_id)

    client.delete(f"{API}/uploads/{upload_id}")
    assert _item_status(client, case_id, "marriage_certificate") == "not_started"
    assert "missing_marriage_certificate" in _issue_codes(client, case_id)


def test_changes_do_not_review_a_case_before_the_user_asks(client, session):
    case_id = _case(client)
    _upload(client, case_id, "marriage_certificate", _pdf_bytes(), "certificate.pdf")

    assert client.get(f"{API}/cases/{case_id}").json()["readiness_label"] == "Not started"


def _seed_complete_case(session: Session) -> CaseRecord:
    sample = sample_answers()
    case = _create_case(session, "Complete case")
    _seed_base_intake(session, case, sample)
    seed_i485(session, case, sample)
    for form_key in ("i130", "i130a", "i864", "i765", "i131"):
        seed_supplemental_form(session, case, form_key, sample)
    _seed_uploads(session, case)
    session.commit()
    generate_checklist(session, case.id)
    return case


def test_case_is_ready_without_uploading_forms_lucy_generates(session):
    case = _seed_complete_case(session)
    for upload in session.exec(select(UploadedDocument)).all():
        if (upload.checklist_item_code or "").startswith("form_"):
            session.delete(upload)
    session.commit()

    issues, summary = run_qa(session, case.id)

    assert [issue.code for issue in issues] == []
    assert summary["label"] == "Ready to print and assemble"
    assert any(code.startswith("form_") for code, *_ in UPLOADS)


def test_started_supplemental_form_reports_missing_and_risky_answers(client, session):
    case_id = _case(client)
    pages = client.get(f"{API}/content/forms/i864/questionnaire").json()["pages"]
    page = next(page for page in pages if any(question["id"] == "household_size" for question in page["questions"]))
    client.post(
        f"{API}/cases/{case_id}/forms/i864/ingestion/page",
        json={"page_id": page["id"], "answers": {"i864_only_principal_immigrant": False}},
    )
    client.post(f"{API}/cases/{case_id}/qa/run")

    codes = _issue_codes(client, case_id)
    assert "i864_missing_required_answers" in codes
    assert "missing_form_i864" not in codes
    assert any(code.endswith("_i864_only_principal_immigrant") for code in codes)


def test_packet_keeps_a_signed_upload_until_lucy_has_the_answers(client, session, tmp_path):
    case_id = _case(client)
    _upload(client, case_id, "form_i485", _pdf_bytes(), "signed-i485.pdf")

    packet = client.post(f"{API}/cases/{case_id}/packet-assembly/generate", json={"state_code": "TX"}).json()

    i485 = [
        item["source_type"]
        for item in packet["included_documents"]
        if item["form_key"] == "i485" or item["checklist_item_code"] == "form_i485"
    ]
    assert i485 == ["upload"]
    assert any(warning.startswith("Form I-485: this packet uses your uploaded copy") for warning in packet["warnings"])


def test_packet_says_when_a_generated_form_replaces_an_upload(session, tmp_path):
    case = _seed_complete_case(session)

    result = assemble_packet_pdf(session=session, case_id=case.id, state_code="TX", output_dir=tmp_path / "packet")

    generated = {item["form_key"] for item in result.included_documents if item["source_type"] == "generated_form"}
    assert {"i485", "i864", "i130", "i130a"} <= generated
    assert any("leaves out your uploaded copy" in warning for warning in result.warnings)


def test_pdf_generation_ignores_a_caller_chosen_path(client, session, tmp_path):
    case_id = _case(client)
    victim = tmp_path / "victim.txt"
    victim.write_text("precious")
    body = {"output_path": str(victim), "output_dir": str(tmp_path / "elsewhere")}

    for url in ("i485-ingestion/generate-pdf", "forms/i765/ingestion/generate-pdf"):
        response = client.post(f"{API}/cases/{case_id}/{url}", json=body)
        assert response.status_code == 200
        assert Path(response.json()["generated_pdf"]).parent == settings.generated_dir

    assert victim.read_text() == "precious"
    assert not (tmp_path / "elsewhere").exists()


@pytest.mark.parametrize("bad_value", [2.5, "two", 0, -1])
def test_unusable_household_size_is_rejected_everywhere(client, session, bad_value):
    case_id = _case(client)
    pages = client.get(f"{API}/content/forms/i864/questionnaire").json()["pages"]
    page = next(page for page in pages if any(question["id"] == "household_size" for question in page["questions"]))

    responses = [
        client.post(
            f"{API}/cases/{case_id}/forms/i864/ingestion/page",
            json={"page_id": page["id"], "answers": {"household_size": bad_value}},
        ),
        client.post(
            f"{API}/cases/{case_id}/intake/step",
            json={"step_key": "baseline", "payload": {"household_size": bad_value}},
        ),
    ]

    assert [response.status_code for response in responses] == [422, 422]
    assert "whole number" in responses[0].json()["detail"]


def test_bad_dates_and_income_are_rejected(client, session):
    case_id = _case(client)
    for payload in ({"marriage_date": "13/45/2020"}, {"annual_income": "a lot"}):
        response = client.post(f"{API}/cases/{case_id}/intake/step", json={"step_key": "extra", "payload": payload})
        assert response.status_code == 422


def test_a_stored_fraction_does_not_break_the_case_list(client, session):
    _case(client)
    marriage = session.exec(select(MarriageRecord)).one()
    marriage.household_size = 2.5
    session.add(marriage)
    session.commit()

    response = client.get(f"{API}/cases")

    assert response.status_code == 200
    assert response.json()[0]["marriage"]["household_size"] is None


def _field(path: Path, name: str) -> str | None:
    for page in PdfReader(path).pages:
        for annotation in page.get("/Annots") or []:
            widget = annotation.get_object()
            if widget.get("/T") == name:
                return widget.get("/V")
    raise AssertionError(name)


def test_payment_form_keeps_two_word_family_names(client, session):
    case_id = _case(client)

    response = client.post(
        f"{API}/cases/{case_id}/g1450/generate", json={**CARD, "selected_checklist_codes": ["form_i485"]}
    )

    path = Path(response.json()["generated"][0]["generated_pdf"])
    assert _field(path, "FamilyName[0]") == "Garcia Lopez"
    assert _field(path, "GivenName[0]") == "Maria"
    assert _field(path, "CCHolderFamilyName[0]") == "Ruiz Mora"
    assert _field(path, "CCHolderGivenName[0]") == "Ana"
    assert not _field(path, "MiddleName[0]")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"credit_card_number": "4111111111111112"}, "not a valid Visa"),
        ({"credit_card_number": "4111111111111111999"}, "not a valid Visa"),
        ({"credit_card_type": "Mastercard"}, "not a valid Mastercard"),
        ({"expiration_month": "13"}, "month"),
        ({"expiration_month": "11", "expiration_year": "2026"}, "expired"),
        ({"expiration_year": "20"}, "expired"),
        ({"security_code": "1234"}, "3 digits"),
    ],
)
def test_card_details_that_cannot_be_charged_are_rejected(change, message):
    with pytest.raises(ValueError, match=message):
        validate_g1450_payload({**CARD, **change}, today=date(2026, 12, 31))


def test_card_details_valid_through_the_expiration_month():
    validate_g1450_payload({**CARD, "expiration_month": "12", "expiration_year": "26"}, today=date(2026, 12, 31))
    amex = {"credit_card_type": "Amex", "credit_card_number": "378282246310005", "security_code": "1234"}
    validate_g1450_payload({**CARD, **amex}, today=date(2026, 12, 31))


def test_packet_rejects_a_bad_card_instead_of_leaving_out_payment(client, session):
    case_id = _case(client)
    response = client.post(
        f"{API}/cases/{case_id}/packet-assembly/generate",
        json={"state_code": "TX", "g1450_payment": {**CARD, "expiration_year": "2020"}},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "The card has expired."


def test_payment_details_stay_in_the_packet_and_can_be_deleted(client, session, tmp_path):
    case_id = _case(client)
    packet = client.post(
        f"{API}/cases/{case_id}/packet-assembly/generate", json={"state_code": "TX", "g1450_payment": CARD}
    ).json()
    generated = settings.generated_dir

    assert packet["included_documents"][0]["section"] == "Payment"
    assert PAYMENT_DETAILS_WARNING in packet["warnings"]
    assert list(generated.glob(f"{case_id}-*-g-1450.pdf")) == []

    client.post(f"{API}/cases/{case_id}/g1450/generate", json={**CARD, "selected_checklist_codes": ["form_i485"]})
    assert len(list(generated.glob(f"{case_id}-*-g-1450.pdf"))) == 1

    assert client.delete(f"{API}/cases/{case_id}/payment-files").json() == {"deleted_count": 3, "kept_files": []}
    assert list(generated.glob(f"{case_id}-*-g-1450.pdf")) == []
    assert list(generated.glob(f"{case_id}-full-packet*")) == []
    assert list(generated.glob(f"{case_id}-*.pdf"))


def test_deleting_payment_files_keeps_a_packet_without_payment(client, session, tmp_path):
    case_id = _case(client)
    client.post(f"{API}/cases/{case_id}/packet-assembly/generate", json={"state_code": "TX"})

    assert client.delete(f"{API}/cases/{case_id}/payment-files").json() == {"deleted_count": 0, "kept_files": []}
    assert (settings.generated_dir / f"{case_id}-full-packet.pdf").exists()


def test_deleting_a_case_removes_its_records_and_files_only(client, session, tmp_path):
    kept_id, removed_id = _case(client), _case(client)
    for case_id in (kept_id, removed_id):
        _upload(client, case_id, "marriage_certificate", _pdf_bytes(), "certificate.pdf")
        client.post(f"{API}/cases/{case_id}/qa/run")
        client.post(f"{API}/cases/{case_id}/packet-assembly/generate", json={"state_code": "TX"})

    assert client.delete(f"{API}/cases/{removed_id}").status_code == 200

    assert client.get(f"{API}/cases/{removed_id}").status_code == 404
    assert [case["id"] for case in client.get(f"{API}/cases").json()] == [kept_id]
    for table in CASE_TABLES:
        assert {str(row.case_id) for row in session.exec(select(table))} <= {kept_id}
    assert session.exec(select(AuditLog)).first() is not None
    assert list((settings.generated_dir).glob(f"{removed_id}-*")) == []
    assert (settings.generated_dir / f"{kept_id}-full-packet.pdf").exists()
    assert len(list((tmp_path / "uploads").iterdir())) == 1
    assert client.delete(f"{API}/cases/{removed_id}").status_code == 404


def _add_form_upload(session: Session, case: CaseRecord, code: str, name: str, content: bytes, **fields) -> UploadedDocument:
    (settings.upload_dir / name).write_bytes(content)
    upload = UploadedDocument(
        case_id=case.id,
        checklist_item_code=code,
        original_filename=name,
        stored_filename=name,
        upload_status="confirmed",
        **{"mime_type": "application/pdf", **fields},
    )
    session.add(upload)
    session.commit()
    return upload


def _forms_printed(result) -> list[str]:
    return [
        f"{item['source_type']}:{item['form_key'] or item['checklist_item_code']}"
        for item in result.included_documents
        if (item["form_key"] or item["checklist_item_code"] or "").removeprefix("form_") in {"i130", "i130a", "i485", "i864"}
    ]


def _case_without_form_uploads(session: Session) -> CaseRecord:
    case = _seed_complete_case(session)
    for upload in session.exec(select(UploadedDocument)).all():
        if (upload.checklist_item_code or "").startswith("form_"):
            session.delete(upload)
    session.commit()
    return case


@pytest.mark.parametrize(
    ("unfinished", "expected", "is_ready"),
    [
        # Lucy's I-130 replaces the upload, so the I-130A inside that upload is not printed either.
        ("i130a", ["generated_form:i130", "generated_form:i130a"], False),
        ("i130", ["upload:form_i130"], True),
    ],
)
def test_review_and_packet_agree_on_a_combined_i130_upload(
    session, tmp_path, monkeypatch, unfinished, expected, is_ready
):
    case = _case_without_form_uploads(session)
    combined = {"satisfies_checklist_codes": ["form_i130", "form_i130a"]}
    _add_form_upload(session, case, "form_i130", "combined.pdf", _pdf_bytes(), extracted_fields=combined)
    monkeypatch.setattr(form_readiness, "missing_required_count", lambda _s, _c, key: 3 if key == unfinished else 0)

    issues, summary = run_qa(session, case.id)
    result = assemble_packet_pdf(session=session, case_id=case.id, state_code="TX", output_dir=tmp_path / "packet")

    assert [form for form in _forms_printed(result) if "i130" in form] == expected
    assert (summary["label"] == "Ready to print and assemble") is is_ready
    assert ("i130a_missing_required_answers" in {issue.code for issue in issues}) is not is_ready


def test_an_unusable_form_upload_does_not_count_as_the_form(session, tmp_path):
    case = _create_case(session, "Unusable upload")
    _seed_base_intake(session, case, sample_answers())
    session.commit()
    generate_checklist(session, case.id)
    _add_form_upload(session, case, "form_i864", "photo.jpg", _image_bytes("JPEG"), mime_type="image/jpeg")
    _add_form_upload(session, case, "form_i485", "broken.pdf", b"%PDF-1.7 broken")

    issues, _ = run_qa(session, case.id)
    result = assemble_packet_pdf(session=session, case_id=case.id, state_code="TX", output_dir=tmp_path / "packet")

    assert {"missing_form_i864", "missing_form_i485"} <= {issue.code for issue in issues}
    assert sum("your uploaded copy cannot be used" in warning for warning in result.warnings) == 2


def test_packet_prints_only_the_newest_copy_of_a_form(session, tmp_path):
    case = _create_case(session, "Two copies")
    _seed_base_intake(session, case, sample_answers())
    session.commit()
    _add_form_upload(session, case, "form_i485", "old.pdf", _pdf_bytes(), version=1)
    newest = _add_form_upload(session, case, "form_i485", "new.pdf", _pdf_bytes(), version=2)

    result = assemble_packet_pdf(session=session, case_id=case.id, state_code="TX", output_dir=tmp_path / "packet")

    printed = [item["upload_id"] for item in result.included_documents if item["checklist_item_code"] == "form_i485"]
    assert printed == [str(newest.id)]


def test_sixteen_bit_scans_keep_their_shading(tmp_path):
    from app.services.evidence_images import image_to_letter_pdf

    path = tmp_path / "scan.png"
    Image.new("I;16", (200, 200), 32768).save(path)
    page = PdfReader(image_to_letter_pdf(path)).pages[0].images[0].image.convert("L")

    assert 118 <= page.getpixel((page.width // 2, page.height // 2)) <= 138


def test_multi_picture_jpegs_are_stored_as_jpegs(client, session):
    output = BytesIO()
    photo = Image.new("RGB", (200, 100), "red")
    photo.save(output, "MPO", save_all=True, append_images=[photo])

    _, sent = _send(client, _case(client), "marriage_certificate", output.getvalue(), "photo.jpg", "image/jpeg")

    assert sent.json()["mime_type"] == "image/jpeg"


def test_a_locked_pdf_is_rejected_before_it_can_replace_a_good_file(client, session):
    writer = PdfWriter(clone_from=BytesIO(_pdf_bytes()))
    writer.encrypt("secret")
    locked = BytesIO()
    writer.write(locked)

    _, sent = _send(client, _case(client), "sponsor_tax_return", locked.getvalue(), "locked.pdf")

    assert sent.status_code == 400
    assert "without a password" in sent.json()["detail"]


def test_replacing_a_file_keeps_a_stored_copy_another_item_uses(client, session):
    case_id = _case(client)
    case = session.exec(select(CaseRecord)).one()
    for code in ("joint_lease", "utility_bills"):
        _add_form_upload(session, case, code, "scan.pdf", _pdf_bytes())

    _upload(client, case_id, "joint_lease", _pdf_bytes(), "new-lease.pdf", replace_existing=True)
    assert (settings.upload_dir / "scan.pdf").exists()

    utility = session.exec(select(UploadedDocument).where(UploadedDocument.checklist_item_code == "utility_bills")).one()
    client.delete(f"{API}/uploads/{utility.id}")
    assert not (settings.upload_dir / "scan.pdf").exists()


def test_a_file_open_elsewhere_does_not_undo_a_deletion(client, session, monkeypatch):
    case_id = _case(client)
    _upload(client, case_id, "joint_lease", _pdf_bytes(), "one.pdf")

    def locked(self, missing_ok=False):
        raise PermissionError("in use")

    monkeypatch.setattr(uploads_service.Path, "unlink", locked)
    _upload(client, case_id, "joint_lease", _pdf_bytes(), "two.pdf", replace_existing=True)
    assert [item["original_filename"] for item in client.get(f"{API}/cases/{case_id}/uploads").json()] == ["two.pdf"]

    response = client.delete(f"{API}/cases/{case_id}")
    assert response.status_code == 200
    assert any(path.endswith("two.pdf") for path in response.json()["kept_files"])
    assert client.get(f"{API}/cases/{case_id}").status_code == 404


def test_a_photo_cut_short_is_rejected(client, session):
    photo = Image.effect_noise((400, 400), 80).convert("RGB")
    output = BytesIO()
    photo.save(output, "JPEG")
    content = output.getvalue()

    _, sent = _send(client, _case(client), "marriage_certificate", content[: len(content) // 2], "photo.jpg")

    assert sent.status_code == 400


def test_a_pdf_with_a_page_that_cannot_be_copied_is_not_readable():
    from app.services.evidence_images import pdf_is_readable

    content = _pdf_bytes()
    assert pdf_is_readable(BytesIO(content))
    assert not pdf_is_readable(BytesIO(content.replace(b"/Type /Page\n", b"/Type /Pagx\n", 1).replace(b"/Kids", b"/Kidz", 1)))


def test_versions_keep_rising_after_a_replacement(client, session):
    case_id = _case(client)
    for name in ("one.pdf", "two.pdf"):
        _upload(client, case_id, "joint_lease", _pdf_bytes(), name)
    _upload(client, case_id, "joint_lease", _pdf_bytes(), "three.pdf", replace_existing=True)
    _upload(client, case_id, "joint_lease", _pdf_bytes(), "four.pdf")

    versions = {item["original_filename"]: item["version"] for item in client.get(f"{API}/cases/{case_id}/uploads").json()}
    assert versions == {"three.pdf": 3, "four.pdf": 4}


def test_a_usable_i485_upload_settles_answers_missing_in_lucy(session):
    case = _create_case(session, "Uploaded I-485")
    _seed_base_intake(session, case, sample_answers())
    session.commit()
    generate_checklist(session, case.id)
    save_i485_page_answers(session, case.id, "page_01_identity", {"beneficiary_last_name": "Garcia"})
    session.commit()
    assert "i485_missing_required_answers" in {issue.code for issue in run_qa(session, case.id)[0]}

    _add_form_upload(session, case, "form_i485", "signed.pdf", _pdf_bytes())
    assert "i485_missing_required_answers" not in {issue.code for issue in run_qa(session, case.id)[0]}


def test_upload_filename_from_the_client_cannot_leave_the_upload_folder_or_be_too_long(client: TestClient):
    case_id = _case(client)

    for name in ("../../outside.pdf", "C:\\Windows\\outside.pdf", f"{'long name ' * 25}.pdf"):
        upload_id, response = _send(client, case_id, "photos_together", _pdf_bytes(), name)

        assert response.status_code == 200
        stored = settings.upload_dir / response.json()["stored_filename"]
        assert stored.resolve().parent == settings.upload_dir.resolve()
        assert stored.name.startswith(upload_id)
        assert stored.is_file()
