"""Regression tests for uploads, review refresh, readiness, and deletion through the API."""

from __future__ import annotations

from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from uuid import UUID

from case_helpers import make_session
from fastapi.testclient import TestClient
from pdf_form_assertions import pdf_field_values
from PIL import Image
from pypdf import PdfReader, PdfWriter
import pytest
from sqlmodel import Session, select

from app.cli.seed_happy_path import (
    _create_case,
    _seed_base_intake,
    _seed_uploads,
    sample_answers,
    seed_i485,
    seed_supplemental_form,
)
from app.content.supplemental_forms import get_supplemental_form_config
from app.core.config import settings
from app.db.session import get_session
from app.main import app
from app.models.entities import AuditLog, CaseRecord, MarriageRecord, QAIssue, UploadedDocument
from app.services import form_readiness, packet_assembly
from app.services import uploads as uploads_service
from app.services.case_removal import CASE_TABLES
from app.services.checklist import generate_checklist
from app.services.evidence_images import image_to_letter_pdf, pdf_is_readable
from app.services.filing_validation import validate_case_filings
from app.services.form_ingestion import get_form_state, save_form_page_answers
from app.services.g1450 import validate_g1450_payload
from app.services.i485 import (
    I485_QUESTIONNAIRE,
    get_i485_state,
    import_i485_answers_from_upload,
    save_i485_page_answers,
)
from app.services.intake import upsert_intake_step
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
    (tmp_path / "uploads").mkdir()
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    with make_session() as database_session:
        yield database_session


@pytest.fixture
def client(session: Session):
    app.dependency_overrides[get_session] = lambda: session
    yield TestClient(app)
    app.dependency_overrides.clear()


def _pdf_bytes() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def _image_bytes(image_format: str) -> bytes:
    output = BytesIO()
    Image.new("RGB", (400, 200), "red").save(output, image_format)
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
    return request["upload_id"], client.post(request["upload_url"], files={"file": (name, content, mime)})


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


@pytest.mark.slow
@pytest.mark.parametrize("image_format", ["JPEG", "PNG"])
def test_image_evidence_prints_as_a_letter_page(client, session, image_format):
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
    assert client.post(f"{API}/uploads/{upload_id}/confirm", json={}).status_code == 404
    assert client.get(f"{API}/cases/{case_id}/uploads").json() == []

    request = client.post(
        f"{API}/cases/{case_id}/uploads/request",
        json={"checklist_item_code": "joint_lease", "original_filename": "lease.pdf", "mime_type": "application/pdf"},
    ).json()
    assert client.post(f"{API}/uploads/{request['upload_id']}/confirm", json={}).status_code == 400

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
    case = _case_without_form_uploads(session)

    issues, summary = run_qa(session, case.id)

    assert [issue.code for issue in issues] == []
    assert summary["label"] == "Ready to print and assemble"


def test_started_supplemental_form_reports_missing_and_risky_answers(client, session):
    case_id = _case(client)
    pages = client.get(f"{API}/content/forms/i864/questionnaire").json()["pages"]
    page = next(page for page in pages if any(question["id"] == "household_size" for question in page["questions"]))
    client.post(
        f"{API}/cases/{case_id}/forms/i864/ingestion/page",
        json={"page_id": page["id"], "answers": {"i864_only_principal_immigrant": False}},
    )
    client.post(f"{API}/cases/{case_id}/qa/run")

    titles = {issue["code"]: issue["title"] for issue in client.get(f"{API}/cases/{case_id}/qa").json()["issues"]}
    assert "i864_missing_required_answers" in titles
    assert "missing_form_i864" not in titles
    label = next(question["label"] for question in page["questions"] if question["id"] == "i864_only_principal_immigrant")
    assert any(
        code.endswith("_i864_only_principal_immigrant") and title.endswith(label) for code, title in titles.items()
    )


def test_case_details_can_be_cleared_but_the_name_cannot(client, session):
    case_id = _case(client)
    url = f"{API}/cases/{case_id}"
    client.patch(url, json={"petitioner_email": "ana@example.com"})

    cleared = client.patch(url, json={"petitioner_email": None})

    assert cleared.json()["petitioner_email"] is None
    assert cleared.json()["case_name"] == "Workflow case"
    assert client.patch(url, json={"case_name": None}).status_code == 422


def test_review_confirmations_survive_a_recalculation(client, session):
    case_id = _case(client)
    codes = ("review_current_fees", "review_form_editions")

    def statuses() -> list[str]:
        client.post(f"{API}/cases/{case_id}/checklist/generate")
        return [_item_status(client, case_id, code) for code in codes]

    def tick(code: str, status: str) -> None:
        items = client.get(f"{API}/cases/{case_id}/checklist").json()["items"]
        item_id = next(item["id"] for item in items if item["code"] == code)
        saved = client.patch(f"{API}/checklist-items/{item_id}", json={"completion_status": status})
        assert saved.json()["completion_status"] == status

    for code in codes:
        tick(code, "complete")
    assert statuses() == ["complete", "complete"]
    tick(codes[0], "not_started")
    assert statuses() == ["not_started", "complete"]


def test_an_upload_takes_only_one_file(client, session):
    upload_id, _ = _send(client, _case(client), "joint_lease", _pdf_bytes(), "one.pdf")

    second = client.post(f"{API}/uploads/{upload_id}/binary", files={"file": ("two.pdf", _pdf_bytes(), "application/pdf")})

    assert second.status_code == 409
    assert [path.name for path in settings.upload_dir.iterdir()] == [f"{upload_id}-one.pdf"]


@pytest.mark.parametrize(
    "body", [{"carrier": "FedEx Ground"}, {"g1450_payment": CARD, "g1450_selected_checklist_codes": []}]
)
def test_packet_request_rejects_an_unknown_carrier_and_a_card_without_fees(client, session, body):
    response = client.post(f"{API}/cases/{_case(client)}/packet-assembly/generate", json={"state_code": "TX", **body})

    assert response.status_code == 422


@pytest.mark.slow
def test_packet_without_fees_names_a_form_that_is_open_elsewhere(client, session, monkeypatch):
    case_id = _case(client)

    def locked(**_kwargs):
        raise PermissionError(13, "Permission denied", f"{case_id}-i-485.pdf")

    monkeypatch.setattr(packet_assembly, "generate_i485_pdf", locked)
    response = client.post(
        f"{API}/cases/{case_id}/packet-assembly/generate",
        json={"state_code": "TX", "g1450_selected_checklist_codes": []},
    )

    assert response.status_code == 200
    packet = response.json()
    assert packet["missing_form_labels"] == ["Form I-485"]
    assert any(warning.startswith("This packet is missing Form I-485.") for warning in packet["warnings"])
    skipped = next(item for item in packet["skipped_documents"] if item["source_type"] == "generated_form")
    assert f"{case_id}-i-485.pdf is open in another program" in skipped["reason"]
    assert not any(item["section"] == "Payment" for item in packet["skipped_documents"])


@pytest.mark.slow
def test_payment_files_are_found_after_an_interrupted_or_blocked_packet(client, session, monkeypatch):
    case_id = _case(client)
    url = f"{API}/cases/{case_id}/packet-assembly/generate"
    client.post(url, json={"state_code": "TX"})
    packet = settings.generated_dir / f"{case_id}-full-packet.pdf"
    single = settings.generated_dir / f"{case_id}-g-1450.pdf"
    single.write_bytes(_pdf_bytes())

    def stopped(*_args, **_kwargs):
        raise PermissionError(13, "Permission denied", str(packet))

    monkeypatch.setattr(packet_assembly, "_write_manifest", stopped)
    response = client.post(url, json={"state_code": "TX", "g1450_payment": CARD})
    assert response.status_code == 409
    assert f"{packet.name} is open in another program" in response.json()["detail"]

    assert client.delete(f"{API}/cases/{case_id}/payment-files").json() == {"deleted_count": 2, "kept_files": []}
    assert not packet.exists()
    assert not single.exists()


@pytest.mark.parametrize(("saved", "carried"), [(True, None), (False, False)])
def test_an_answer_about_one_tax_year_is_not_a_yes_for_three(client, session, saved, carried):
    case_id = _case(client)
    page_id = next(
        page["id"]
        for page in get_supplemental_form_config("i864")["pages"]
        if any(question["id"] == "i864_filed_three_recent_tax_returns" for question in page["questions"])
    )
    upsert_intake_step(
        session, UUID(case_id), f"form_ingestion:i864:{page_id}", {"answers": {"i864_filed_recent_tax_return": saved}}
    )
    session.commit()

    answers = client.get(f"{API}/cases/{case_id}/forms/i864/ingestion").json()["answers"]
    assert answers.get("i864_filed_three_recent_tax_returns") is carried
    assert "i864_filed_recent_tax_return" not in answers


def test_routes_without_their_own_tests_answer(client):
    case_id = _case(client)
    case_url = f"{API}/cases/{case_id}"
    item = client.post(f"{case_url}/checklist/generate").json()["items"][0]

    assert client.patch(f"{API}/checklist-items/{item['id']}", json={"completion_status": "uploaded"}).json()["id"] == item["id"]
    assert client.post(f"{case_url}/invite", json={"email": "spouse@example.com", "role": "beneficiary"}).is_success
    assert client.post(f"{case_url}/intake/step", json={"step_key": "baseline", "payload": {"has_children": False}}).is_success
    assert client.get(f"{case_url}/intake").json()["merged"]["has_children"] is False
    assert client.post(f"{case_url}/intake/submit").status_code == 422  # Required answers are missing.
    assert client.get(f"{case_url}/readiness").is_success
    for path in ("countries/CO", "explanations", "uscis-requirements", "i485-questionnaire"):
        assert client.get(f"{API}/content/{path}").json()


def test_packet_keeps_a_signed_upload_until_lucy_has_the_answers(client, session):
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


@pytest.mark.slow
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


def test_payment_form_keeps_two_word_family_names(client, session):
    case_id = _case(client)

    response = client.post(
        f"{API}/cases/{case_id}/g1450/generate", json={**CARD, "selected_checklist_codes": ["form_i485"]}
    )

    values = pdf_field_values(Path(response.json()["generated"][0]["generated_pdf"]))
    assert values["FamilyName[0]"] == {"Garcia Lopez"}
    assert values["GivenName[0]"] == {"Maria"}
    assert values["CCHolderFamilyName[0]"] == {"Ruiz Mora"}
    assert values["CCHolderGivenName[0]"] == {"Ana"}
    assert values["MiddleName[0]"] == {""}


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


@pytest.mark.slow
def test_payment_details_stay_in_the_packet_and_can_be_deleted(client, session):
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


@pytest.mark.slow
def test_deleting_payment_files_keeps_a_packet_without_payment(client, session):
    case_id = _case(client)
    client.post(f"{API}/cases/{case_id}/packet-assembly/generate", json={"state_code": "TX"})

    assert client.delete(f"{API}/cases/{case_id}/payment-files").json() == {"deleted_count": 0, "kept_files": []}
    assert (settings.generated_dir / f"{case_id}-full-packet.pdf").exists()


@pytest.mark.slow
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


@pytest.mark.slow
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


@pytest.mark.slow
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


@pytest.mark.slow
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
    upload_id, _ = _send(client, case_id, "joint_lease", _pdf_bytes(), "two.pdf")
    confirmed = client.post(f"{API}/uploads/{upload_id}/confirm", json={"replace_existing": True}).json()
    assert [Path(path).name.endswith("-one.pdf") for path in confirmed["kept_files"]] == [True]
    assert [item["original_filename"] for item in client.get(f"{API}/cases/{case_id}/uploads").json()] == ["two.pdf"]

    other_id = _upload(client, case_id, "utility_bills", _pdf_bytes(), "bill.pdf")
    deleted = client.delete(f"{API}/uploads/{other_id}").json()
    assert [Path(path).name for path in deleted["kept_files"]] == [f"{other_id}-bill.pdf"]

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


READY = "Ready to print and assemble"
LOW_INCOME = "form_i864_income_below_i864p_guideline"


def _answer_form(session: Session, case: CaseRecord, form_key: str, **changes) -> None:
    saved = get_form_state(session, case.id, form_key)["answers"]
    for page in get_supplemental_form_config(form_key)["pages"]:
        ids = {question["id"] for question in page["questions"]}
        if ids & changes.keys():
            answers = {key: value for key, value in {**saved, **changes}.items() if key in ids}
            save_form_page_answers(session, case.id, form_key, page["id"], answers)
    session.commit()


def _answer_i485(session: Session, case: CaseRecord, **changes) -> None:
    saved = get_i485_state(session, case.id)["answers"]
    for page in I485_QUESTIONNAIRE:
        ids = {question["id"] for question in page["questions"]}
        if ids & changes.keys():
            answers = {key: value for key, value in {**saved, **changes}.items() if key in ids}
            save_i485_page_answers(session, case.id, page["id"], answers)
    session.commit()


def _review(session: Session, case: CaseRecord) -> tuple[dict[str, QAIssue], str]:
    issues, summary = run_qa(session, case.id)
    codes = [issue.code for issue in issues]
    assert len(codes) == len(set(codes))
    return {issue.code: issue for issue in issues}, summary["label"]


def test_low_income_keeps_a_complete_case_from_reading_ready(client, session):
    case = _case_without_form_uploads(session)
    _answer_form(session, case, "i864", household_size=2, annual_income=5000)

    response = client.post(f"{API}/cases/{case.id}/qa/run").json()

    assert [issue["code"] for issue in response["issues"]] == [LOW_INCOME]
    issue = response["issues"][0]
    assert issue["checklist_item_code"] == "form_i864"
    # Blocking would lock printing for good, because Lucy cannot record a joint sponsor.
    assert issue["severity"] == "important"
    assert response["summary"]["label"] == "Ready for final review"
    for text in ("$5,000", "$27,050", "assets", "household member", "joint sponsor"):
        assert text in issue["description"]


@pytest.mark.parametrize(
    ("answers", "severity"),
    [
        ({"annual_income": 27050}, None),
        # Above the 2025 guideline but below the 2026 one.
        ({"annual_income": 26500}, "important"),
        ({"annual_income": 20000, "i864_total_assets": 21149}, "important"),
        # A U.S. citizen's spouse needs assets of three times the gap: 3 x 7,050.
        ({"annual_income": 20000, "i864_total_assets": 21150}, "recommended"),
        (
            {
                "annual_income": 20000,
                "i864_household_income": 40000,
                "i864_household_members_combining_income_count": 1,
            },
            "recommended",
        ),
        # With nobody else counted, a household total may be left over from an earlier income answer.
        ({"annual_income": 20000, "i864_household_income": 40000}, "important"),
        ({"annual_income": 22000, "spouse_us_military": True}, None),
        ({"annual_income": 30000, "petitioner_current_state": "Alaska"}, "important"),
        ({"annual_income": 30000, "petitioner_current_state": "California"}, None),
        # The guideline follows where the sponsor lives, not where mail goes.
        (
            {
                "annual_income": 30000,
                "petitioner_current_state": "CA",
                "i864_physical_same_as_mailing": False,
                "petitioner_physical_address_line1": "1 Beach Rd",
                "petitioner_physical_city": "Honolulu",
                "petitioner_physical_state": "HI",
                "petitioner_physical_zip": "96801",
            },
            "important",
        ),
        ({"annual_income": 30000, "household_size": "3.0"}, "important"),
    ],
)
def test_low_income_finding_follows_how_the_sponsor_qualifies(session, answers, severity):
    case = _case_without_form_uploads(session)
    _answer_form(session, case, "i864", **{"i864_total_assets": 0, **answers})

    issues, label = _review(session, case)

    assert {code: issue.severity for code, issue in issues.items()} == ({LOW_INCOME: severity} if severity else {})
    assert (label == READY) is (severity is None)


def test_a_sponsor_with_no_income_can_still_proceed(session):
    case = _case_without_form_uploads(session)
    _answer_form(session, case, "i864", annual_income=0, employment_status="unemployed", i864_total_assets=0)

    issues, _ = _review(session, case)

    assert LOW_INCOME in issues
    assert "blocking" not in {issue.severity for issue in issues.values()}


def test_income_check_uses_the_i864_household_size(session):
    case = _case_without_form_uploads(session)
    _answer_form(session, case, "i864", household_size=5, annual_income=40000)
    # I-485 Item 57 may count fewer people, and both answers are saved under one key.
    _answer_i485(session, case, household_size=2)

    issues, _ = _review(session, case)

    assert set(issues) == {LOW_INCOME}
    assert "household of 5" in issues[LOW_INCOME].description


def test_an_unlisted_sponsor_state_matters_only_near_the_guideline(session):
    case = _case_without_form_uploads(session)
    _answer_form(session, case, "i864", annual_income=30000, petitioner_current_state="AE")
    assert set(_review(session, case)[0]) == {"form_i864_sponsor_state_not_confirmed"}

    _answer_form(session, case, "i864", annual_income=95000)
    assert _review(session, case) == ({}, READY)


def test_an_uploaded_form_settles_findings_about_the_copy_lucy_would_print(session, monkeypatch):
    case = _case_without_form_uploads(session)
    _answer_form(session, case, "i864", household_size=1, annual_income=5000)
    assert set(_review(session, case)[0]) == {"form_i864_household_size_invalid", LOW_INCOME}

    _add_form_upload(session, case, "form_i864", "signed-i864.pdf", _pdf_bytes())
    monkeypatch.setattr(form_readiness, "missing_required_count", lambda _s, _c, key: 3 if key == "i864" else 0)

    # The income is a fact about the case, so it is still worth checking against the uploaded form.
    assert set(_review(session, case)[0]) == {LOW_INCOME}


def test_missing_address_history_is_reported_once_and_settled_by_an_upload(session, monkeypatch):
    case = _case_without_form_uploads(session)
    moved_in = (date.today() - timedelta(days=400)).isoformat()
    history = "beneficiary_prior_address_history"
    dates = {"beneficiary_address_since": moved_in, "beneficiary_current_address_since": moved_in}
    _answer_i485(session, case, beneficiary_address_since=moved_in, **{history: []})
    _answer_form(session, case, "i130a", beneficiary_address_since=moved_in, **{history: []})
    upsert_intake_step(session, case.id, "moved", {**dates, history: []})
    session.commit()

    issues, label = _review(session, case)
    reported = [code for code in issues if "address_history" in code]
    assert reported == ["form_i485_five_year_address_history_missing"]
    assert issues[reported[0]].severity == "blocking"
    assert label == "Not ready"

    for code in ("form_i485", "form_i130a"):
        _add_form_upload(session, case, code, f"{code}.pdf", _pdf_bytes())
    uploaded = {"i485", "i130a"}
    monkeypatch.setattr(form_readiness, "missing_required_count", lambda _s, _c, key: 3 if key in uploaded else 0)
    reported = [code for code in _review(session, case)[0] if "address_history" in code]
    assert reported == ["intake_address_history_missing"]


def test_a_fact_that_differs_between_forms_is_reported_once(session):
    case = _case_without_form_uploads(session)
    _answer_form(session, case, "i131", beneficiary_date_of_birth="1999-09-09")

    issues, label = _review(session, case)

    assert set(issues) == {"form_i485_beneficiary_date_of_birth_source_of_truth_mismatch"}
    issue = next(iter(issues.values()))
    assert issue.checklist_item_code == "form_i485"
    assert issue.title == "Beneficiary date of birth differs between forms"
    assert "other saved answers have '1999-09-09'" in issue.description
    assert label == "Ready for final review"


def test_facts_written_differently_are_not_a_conflict(session):
    case = _case_without_form_uploads(session)
    _answer_i485(
        session,
        case,
        beneficiary_a_number="123456789",
        beneficiary_i94_number="12345678901",
        petitioner_country_of_birth="United States",
        beneficiary_current_state="CA",
    )
    _answer_form(session, case, "i130", beneficiary_current_state="California")
    _answer_form(session, case, "i864", petitioner_country_of_birth="USA")
    # Saved last, because each form page also saves its own copy of these numbers.
    _answer_form(session, case, "i131", beneficiary_a_number="A-123-456-789", beneficiary_i94_number="123456789 01")

    assert _review(session, case) == ({}, READY)


def test_a_separate_mailing_address_is_not_a_conflict(session):
    case = _case_without_form_uploads(session)
    home = get_form_state(session, case.id, "i765")["answers"]
    mailing = {"address_line1": "PO Box 12", "city": "Berkeley", "zip": "94701"}
    _answer_form(
        session,
        case,
        "i765",
        i765_physical_same_as_mailing=False,
        beneficiary_physical_state=home["beneficiary_mailing_state"],
        **{f"beneficiary_mailing_{key}": value for key, value in mailing.items()},
        **{f"beneficiary_physical_{key}": home[f"beneficiary_mailing_{key}"] for key in mailing},
    )

    assert _review(session, case) == ({}, READY)


def test_a_state_with_a_foreign_country_is_reported_once(session):
    case = _case_without_form_uploads(session)
    shared = {"beneficiary_last_shared_state": "TX", "beneficiary_last_shared_country": "Colombia"}
    _answer_form(session, case, "i130", **shared)

    issues, _ = _review(session, case)

    assert set(issues) == {"form_i130_beneficiary_last_shared_country_state_country_mismatch"}
    assert "TX, Colombia" in next(iter(issues.values())).description


def test_imported_answers_to_check_are_one_issue(session):
    case = _case_without_form_uploads(session)
    fields = {"beneficiary_first_name": "Avery", "beneficiary_last_name": "Garcia"}
    upload = _add_form_upload(
        session, case, "form_i485", "scan.pdf", _pdf_bytes(), extraction_confidence=0.42, extracted_fields=fields
    )
    import_i485_answers_from_upload(session, case.id, upload.id, overwrite=True)
    session.commit()

    issues, _ = _review(session, case)

    assert issues["form_i485_low_confidence_answers"].title == "2 imported I-485 answers need checking"
    assert not any(code.endswith("_low_confidence") for code in issues)


@pytest.mark.parametrize(
    ("facts", "code"),
    [
        ({"petitioner_citizenship_status": "lpr"}, "form_i130_petitioner_not_us_citizen_standard_path"),
        (
            {"beneficiary_location": "abroad", "i130_filing_status": "not_filed"},
            "form_i130_adjustment_path_not_confirmed",
        ),
    ],
)
def test_a_case_outside_the_supported_path_is_blocked(client, session, facts, code):
    case_id = _case(client)
    client.post(f"{API}/cases/{case_id}/intake/step", json={"step_key": "scope", "payload": facts})
    client.post(f"{API}/cases/{case_id}/checklist/generate")

    response = client.post(f"{API}/cases/{case_id}/qa/run").json()

    assert {issue["code"]: issue["severity"] for issue in response["issues"]}[code] == "blocking"


def test_e_notification_details_never_block(session):
    case = _case_without_form_uploads(session)
    upsert_intake_step(session, case.id, "contact", {"g1145_email": "avery", "g1145_mobile_phone": "555-0100"})
    session.commit()

    issues, label = _review(session, case)

    assert {code: issue.severity for code, issue in issues.items()} == {
        "form_g1145_email_invalid": "recommended",
        "form_g1145_mobile_phone_incomplete": "recommended",
    }
    assert label == "Ready for final review"


def test_review_does_not_repeat_what_it_already_reports(client, session):
    _case(client)
    case = session.exec(select(CaseRecord)).one()

    codes = set(_review(session, case)[0])

    assert validate_case_filings(session, case.id)["summary"]["issue_counts"]["blocking"] > 20
    assert {"missing_form_i485", "missing_form_i864", "missing_sponsor_tax_return"} <= codes
    assert not any(code.startswith("form_") for code in codes)


def test_saved_answers_are_compared_with_the_newest_upload(session):
    case = _case_without_form_uploads(session)
    married = get_i485_state(session, case.id)["answers"]["marriage_date"]
    code = "form_i130_marriage_date_uploaded_document_mismatch"

    def upload(version: int, marriage_date: str) -> None:
        fields = {"marriage_date": marriage_date}
        name = f"{version}.pdf"
        _add_form_upload(session, case, "form_i130", name, _pdf_bytes(), version=version, extracted_fields=fields)

    upload(1, "2001-01-01")
    assert code in _review(session, case)[0]
    upload(2, married)
    assert code not in _review(session, case)[0]


def test_an_old_form_upload_matters_only_while_the_packet_uses_it(session, monkeypatch):
    case = _case_without_form_uploads(session)
    fields = {"form_edition": "01/20/24", "signed": False}
    upload = _add_form_upload(
        session, case, "form_i765", "old.pdf", _pdf_bytes(), document_type="form_i765", extracted_fields=fields
    )
    assert _review(session, case) == ({}, READY)

    monkeypatch.setattr(form_readiness, "missing_required_count", lambda _s, _c, key: 3 if key == "i765" else 0)
    assert set(_review(session, case)[0]) == {f"outdated_form_edition_{upload.id}", f"missing_signature_{upload.id}"}


@pytest.mark.parametrize(
    ("saved", "uploaded", "matches"),
    [("f1", "F-1", True), ("f1", "F-1 Student", True), ("esta_vwp", "WT", True), ("f1", "B-2", False)],
)
def test_status_spelling_is_not_a_mismatch(session, saved, uploaded, matches):
    case = _create_case(session, "Status")
    upsert_intake_step(session, case.id, "status", {"beneficiary_current_immigration_status": saved})
    fields = {"beneficiary_current_immigration_status": uploaded}
    upload = _add_form_upload(session, case, "form_i485", "i485.pdf", _pdf_bytes(), extracted_fields=fields)

    codes = {issue.code for issue in run_qa(session, case.id)[0]}

    code = f"intake_document_mismatch_beneficiary_current_immigration_status_{upload.id}"
    assert (code not in codes) is matches


def test_names_are_checked_against_the_newest_file_without_its_missing_middle_name(session):
    case = _create_case(session, "Names")
    names = {"petitioner_first_name": "Ana", "petitioner_middle_name": "Maria", "petitioner_last_name": "Ruiz"}
    upsert_intake_step(session, case.id, "names", names)

    def mismatches(version: int, **fields) -> bool:
        name = f"{version}.pdf"
        _add_form_upload(session, case, "form_i130", name, _pdf_bytes(), version=version, extracted_fields=fields)
        return any("petitioner_name" in issue.code for issue in run_qa(session, case.id)[0])

    assert mismatches(1, petitioner_name="Ana Perez")
    assert not mismatches(2)
    assert not mismatches(3, petitioner_name="Ana Ruiz")


def test_upload_filename_from_the_client_cannot_leave_the_upload_folder_or_be_too_long(client: TestClient):
    case_id = _case(client)

    for name in ("../../outside.pdf", "C:\\Windows\\outside.pdf", f"{'long name ' * 25}.pdf"):
        upload_id, response = _send(client, case_id, "photos_together", _pdf_bytes(), name)

        assert response.status_code == 200
        stored = settings.upload_dir / response.json()["stored_filename"]
        assert stored.resolve().parent == settings.upload_dir.resolve()
        assert stored.name.startswith(upload_id)
        assert stored.is_file()
