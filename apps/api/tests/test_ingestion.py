from __future__ import annotations

from pathlib import Path
from uuid import UUID

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app.content.uscis_requirements import USCIS_REQUIREMENT_BY_CHECKLIST_CODE
from app.core.config import settings
from app.models.entities import CaseRecord, OCRStatus, UploadedDocument, UploadStatus
from app.services import ingestion as ingestion_service
from app.services.i485 import PAGE_BY_QUESTION_ID, get_i485_state, save_i485_page_answers
from app.services.ingestion import InferredDocument, ingest_evidence_directory, scan_document
from app.services.intake import get_merged_case_intake, upsert_intake_step
from app.services.prescreen import save_prescreen_answers


def make_session() -> Session:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def make_inferred_document(
    path: Path,
    *,
    checklist_item_code: str | None,
    document_type: str,
    extracted_fields: dict[str, object] | None = None,
    document_language: str = "english",
    has_translation: bool = False,
    requires_translation: bool = False,
    text: str = "stubbed pdf text",
) -> InferredDocument:
    return InferredDocument(
        source_path=path.as_posix(),
        checklist_item_code=checklist_item_code,
        document_type=document_type,
        document_language=document_language,
        has_translation=has_translation,
        requires_translation=requires_translation,
        text=text,
        extracted_fields={
            "source_path": path.as_posix(),
            "ingested_from_filesystem": True,
            **(extracted_fields or {}),
        },
    )


def write_fake_pdf(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"%PDF-1.4\n% public ingest unit-test placeholder\n%%EOF\n")


def write_text_pdf(path: Path, lines: list[str], password: str | None = None) -> Path:
    """Writes the kind of flattened PDF the scanner reads: one fictional value or label per line."""
    escaped = [line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for line in lines]
    stream = DecodedStreamObject()
    stream.set_data(("BT /F1 6 Tf 7 TL 20 780 Td " + " T* ".join(f"({line}) Tj" for line in escaped) + " ET").encode("ascii"))
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    page[NameObject("/Contents")] = writer._add_object(stream)
    if password:
        writer.encrypt(password, algorithm="RC4-128")
    path.parent.mkdir(parents=True, exist_ok=True)
    writer.write(path)
    return path


def form_block(label: str, values: dict[int, str]) -> list[str]:
    """Lines starting at a form label, with each value at its distance from the label."""
    return [label, *(values.get(offset, "-") for offset in range(1, max(values) + 1))]


def i130_lines(*, marriage_date: str = "05/15/2024", i94_number: str = "898715649A4") -> list[str]:
    return [
        "Form I-130 Edition 04/01/24",
        *form_block("Your Full Name", {6: "Petitioner Jr", 7: "Jordan", 8: "Lee"}),
        "16. How many times have you been married? 1",
        *form_block(
            "18. Date of Current Marriage (if currently married)",
            {2: marriage_date, 4: "19.a. City or Town Reno", 8: "USA", 18: "Sample", 19: "Avery", 20: "Ana"},
        ),
        *form_block("7. Country of Birth", {1: "Medellin", 2: "Colombia"}),
        *form_block(
            "46.a. He or she arrived as a (Class of Admission):",
            {1: "B2", 3: i94_number, 4: "04/10/2025", 8: "10/09/2025", 10: "AB123456"},
        ),
        *form_block(
            "Provide your physical addresses for the last five years",
            {
                6: "and Name 123 Sample Street",
                8: "12.c. City or Town Oakland",
                9: "12.d. 12.e. Zip Code 94607",
                13: "USA",
                18: "and Name Calle 10",
                20: "14.c. City or Town Manizales",
                25: "Colombia",
                26: "01/01/2019",
                27: "04/09/2025",
            },
        ),
        "Employment History",
        "42. Name of Employer/Company",
    ]


def i485_lines(*, date_of_birth: str = "07/19/1990") -> list[str]:
    return [
        f"Form I-485 Edition {USCIS_REQUIREMENT_BY_CHECKLIST_CODE['form_i485']['accepted_edition']}",
        *form_block("Date of Birth (mm/dd/yyyy)3.", {4: "Sample", 5: "Avery", 6: "Ana", 7: date_of_birth}),
        *form_block(
            "What is your current immigration status (if it has changed since your last arrival)?",
            {
                30: "898715649A4",
                31: "10/09/2025",
                32: "B2",
                34: "10/09/2025",
                36: "123 Sample Street",
                37: "Unit 4B",
                38: "Oakland",
                39: "CA",
                40: "94607",
                41: "05/01/2025",
            },
        ),
        *form_block("Current Spouse's Current Physical Address8.", {4: "1", 5: "Petitioner Jr", 6: "Jordan", 15: "94607"}),
    ]


def configure_tmp_ingest(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[Path, Path]:
    repo_root = tmp_path / "repo"
    upload_dir = repo_root / "storage" / "uploads"
    evidence_dir = repo_root / "MARRIAGE_EVIDENCE"
    upload_dir.mkdir(parents=True)
    evidence_dir.mkdir(parents=True)
    monkeypatch.setattr(settings, "upload_dir", upload_dir)
    return evidence_dir, upload_dir


def test_ingest_evidence_directory_uses_public_deterministic_scan_boundary(tmp_path, monkeypatch):
    evidence_dir, upload_dir = configure_tmp_ingest(monkeypatch, tmp_path)
    pdf_paths = {
        "I-130.pdf": evidence_dir / "I-130.pdf",
        "Sample-Form-I-485.pdf": evidence_dir / "I-485" / "Sample-Form-I-485.pdf",
        "Birth_Certificate.pdf": evidence_dir / "I-485" / "Birth_Certificate.pdf",
        "Translated_Birth_Certificate.pdf": evidence_dir / "I-485" / "Translated_Birth_Certificate.pdf",
    }
    for path in pdf_paths.values():
        write_fake_pdf(path)

    inferred_by_name = {
        "I-130.pdf": make_inferred_document(
            pdf_paths["I-130.pdf"],
            checklist_item_code="form_i130",
            document_type="form_i130",
            extracted_fields={
                "petitioner_first_name": "Jordan",
                "petitioner_last_name": "Petitioner",
                "beneficiary_first_name": "Avery",
                "beneficiary_last_name": "Garcia",
                "marriage_date": "2025-07-20",
                "petitioner_first_marriage_detected": True,
                "edition_matches_current_uscis_requirement": True,
                "satisfies_checklist_codes": ["form_i130"],
            },
        ),
        "Sample-Form-I-485.pdf": make_inferred_document(
            pdf_paths["Sample-Form-I-485.pdf"],
            checklist_item_code="form_i485",
            document_type="form_i485",
            extracted_fields={
                "beneficiary_i94_number": "898715649A4",
                "beneficiary_current_immigration_status": "B2",
                "beneficiary_location": "usa",
                "beneficiary_entered_us_legally": True,
                "beneficiary_first_marriage_detected": True,
                "edition_matches_current_uscis_requirement": True,
                "satisfies_checklist_codes": ["form_i485"],
            },
        ),
        "Birth_Certificate.pdf": make_inferred_document(
            pdf_paths["Birth_Certificate.pdf"],
            checklist_item_code="beneficiary_birth_certificate",
            document_type="civil_birth_record",
            document_language="spanish",
            requires_translation=True,
            extracted_fields={
                "beneficiary_country_of_birth": "CO",
                "satisfies_checklist_codes": ["beneficiary_birth_certificate"],
            },
        ),
        "Translated_Birth_Certificate.pdf": make_inferred_document(
            pdf_paths["Translated_Birth_Certificate.pdf"],
            checklist_item_code="beneficiary_birth_certificate",
            document_type="civil_birth_record",
            document_language="spanish",
            has_translation=True,
            extracted_fields={
                "beneficiary_country_of_birth": "CO",
                "satisfies_checklist_codes": [
                    "beneficiary_birth_certificate",
                    "translation_certification",
                ],
            },
        ),
    }
    monkeypatch.setattr(
        ingestion_service,
        "scan_document",
        lambda path: inferred_by_name[path.name],
    )

    imported_upload_ids: list[UUID] = []

    def fake_import_i485_answers_from_upload(session: Session, case_id: UUID, upload_id: UUID):
        upload = session.get(UploadedDocument, upload_id)
        assert upload is not None
        assert upload.upload_status == UploadStatus.confirmed.value
        assert upload.checklist_item_code == "form_i485"
        imported_upload_ids.append(upload_id)
        return {
            "imported_count": 2,
            "skipped_count": 0,
            "proposals": [{"question_id": "beneficiary_first_name"}, {"question_id": "beneficiary_i94_number"}],
            "upload_id": str(upload_id),
        }

    monkeypatch.setattr(
        ingestion_service,
        "import_i485_answers_from_upload",
        fake_import_i485_answers_from_upload,
    )

    session = make_session()
    summary = ingest_evidence_directory(session, evidence_dir)
    case_id = UUID(summary["case_id"])
    uploads = list(session.exec(select(UploadedDocument).where(UploadedDocument.case_id == case_id)))
    by_filename = {upload.original_filename: upload for upload in uploads}
    merged = get_merged_case_intake(session, case_id)

    assert summary["documents_scanned"] == 4
    assert summary["matched_documents"] == 4
    assert summary["unmatched_documents"] == 0
    assert summary["case_name"] == "Jordan & Avery packet"
    assert summary["i485_import"] == {"imported_count": 2, "skipped_count": 0, "proposal_count": 2}
    assert len(imported_upload_ids) == 1
    assert {upload.upload_status for upload in uploads} == {UploadStatus.confirmed.value}
    assert {upload.ocr_status for upload in uploads} == {OCRStatus.complete.value}
    assert all((upload_dir / str(upload.stored_filename)).exists() for upload in uploads)
    assert by_filename["Birth_Certificate.pdf"].has_translation is True
    assert by_filename["Birth_Certificate.pdf"].requires_translation is False
    assert by_filename["Birth_Certificate.pdf"].extracted_fields["paired_translation_detected"] is True
    assert "translation_certification" in by_filename["Birth_Certificate.pdf"].extracted_fields[
        "satisfies_checklist_codes"
    ]
    assert summary["intake_payload"]["first_marriage_for_both"] is True
    assert summary["intake_payload"]["needs_translation"] is True
    assert "reviewed_current_form_editions" not in summary["intake_payload"]
    assert merged["beneficiary_i94_number"] == "898715649A4"
    assert merged["beneficiary_country_of_birth"] == "Colombia"
    assert session.get(CaseRecord, case_id).country_of_focus == "CO"


def test_ingest_evidence_directory_updates_existing_source_upload_without_duplicates(tmp_path, monkeypatch):
    evidence_dir, _ = configure_tmp_ingest(monkeypatch, tmp_path)
    i130_path = evidence_dir / "I-130.pdf"
    write_fake_pdf(i130_path)
    scan_count = 0

    def fake_scan_document(path: Path) -> InferredDocument:
        nonlocal scan_count
        scan_count += 1
        beneficiary_name = "Avery" if scan_count == 1 else "Avery Updated"
        return make_inferred_document(
            path,
            checklist_item_code="form_i130",
            document_type="form_i130",
            extracted_fields={
                "petitioner_first_name": "Jordan",
                "beneficiary_first_name": beneficiary_name,
                "satisfies_checklist_codes": ["form_i130"],
            },
        )

    monkeypatch.setattr(ingestion_service, "scan_document", fake_scan_document)
    session = make_session()

    first_summary = ingest_evidence_directory(session, evidence_dir)
    second_summary = ingest_evidence_directory(session, evidence_dir, case_id=UUID(first_summary["case_id"]))
    case_id = UUID(first_summary["case_id"])
    uploads = list(session.exec(select(UploadedDocument).where(UploadedDocument.case_id == case_id)))
    merged = get_merged_case_intake(session, case_id)

    assert first_summary["documents_scanned"] == 1
    assert second_summary["documents_scanned"] == 1
    assert len(uploads) == 1
    assert uploads[0].version == 1
    assert uploads[0].extracted_fields["beneficiary_first_name"] == "Avery Updated"
    assert merged["beneficiary_first_name"] == "Avery Updated"


def test_scan_i130_extracts_core_relationship_fields(tmp_path):
    document = scan_document(write_text_pdf(tmp_path / "I-130.pdf", i130_lines()))
    fields = document.extracted_fields

    assert document.checklist_item_code == "form_i130"
    assert document.document_language == "unknown"
    assert fields["form_edition"] == "04/01/24"
    assert fields["edition_matches_current_uscis_requirement"] is True
    assert "form_i130a" in fields["satisfies_checklist_codes"]
    assert fields["petitioner_name"] == "Jordan Petitioner Jr"
    assert fields["beneficiary_name"] == "Avery Sample"
    assert fields["marriage_date"] == "2024-05-15"
    assert fields["marriage_place_city"] == "Reno"
    assert fields["beneficiary_country_of_birth"] == "CO"
    assert fields["beneficiary_entered_us_legally"] is True
    assert fields["beneficiary_i94_number"] == "898715649A4"
    assert fields["beneficiary_last_arrival_date"] == "2025-04-10"
    assert fields["beneficiary_current_address"] == "123 Sample Street, Oakland, 94607, USA"
    prior_address = fields["beneficiary_prior_address_history"][0]
    assert prior_address["city"] == "Manizales"
    assert (prior_address["from"], prior_address["to"]) == ("2019-01-01", "2025-04-09")


def test_scan_i130_without_an_i94_number_does_not_claim_an_entry(tmp_path):
    fields = scan_document(write_text_pdf(tmp_path / "I-130.pdf", i130_lines(i94_number="-"))).extracted_fields

    assert "beneficiary_entered_us_legally" not in fields
    assert "beneficiary_location" not in fields


def test_scan_translated_certificate_extracts_the_beneficiary(tmp_path):
    lines = [
        "REPUBLIC OF COLOMBIA",
        "First Surname Second Surname SAMPLE LOPEZ Name(s) AVERY ANA Date of birth",
        "Year 1 9 9 0 Mo. 0 7 Day 1 9 Place of birth MEDELLIN - ANTIOQUIA - COLOMBIA",
    ]
    document = scan_document(write_text_pdf(tmp_path / "Translated_Birth_Certificate.pdf", lines))
    fields = document.extracted_fields

    assert document.checklist_item_code == "beneficiary_birth_certificate"
    assert document.has_translation is True
    assert document.document_language == "spanish"
    assert fields["beneficiary_name"] == "Avery Sample Lopez"
    assert fields["beneficiary_date_of_birth"] == "1990-07-19"
    assert fields["beneficiary_country_of_birth"] == "CO"
    assert "translation_certification" in fields["satisfies_checklist_codes"]


@pytest.mark.parametrize(
    ("filename", "expected_code"),
    [
        ("Birth_Certificate.pdf", "beneficiary_birth_certificate"),
        ("Petitioner_Birth_Certificate.pdf", None),
        ("passport_photo.pdf", "beneficiary_passport_photos"),
        ("Petitioner_passport_photo.pdf", "petitioner_passport_photos"),
    ],
)
def test_petitioner_files_are_not_filed_as_the_beneficiarys(filename, expected_code):
    assert ingestion_service._infer_mapping(Path(filename))[0] == expected_code


def test_ingest_seeds_i485_questionnaire_from_uploaded_form(tmp_path, monkeypatch):
    evidence_dir, _ = configure_tmp_ingest(monkeypatch, tmp_path)
    write_text_pdf(evidence_dir / "Sample-Form-I-485.pdf", i485_lines())
    session = make_session()

    summary = ingest_evidence_directory(session, evidence_dir)
    state = get_i485_state(session, UUID(summary["case_id"]))

    assert summary["i485_import"]["proposal_count"] == summary["i485_import"]["imported_count"] > 0
    assert state["answers"]["beneficiary_first_name"] == "Avery"
    assert state["answers"]["beneficiary_date_of_birth"] == "1990-07-19"
    assert state["answers"]["beneficiary_current_city"] == "Oakland"
    assert state["answers"]["beneficiary_i94_number"] == "898715649A4"
    assert state["answer_sources"]["beneficiary_i94_number"]["source_type"] == "pdf_upload"
    assert summary["kept_saved_answers"] == {}


def test_ingest_records_only_what_the_documents_show(tmp_path, monkeypatch):
    evidence_dir, _ = configure_tmp_ingest(monkeypatch, tmp_path)
    write_text_pdf(evidence_dir / "Lease.pdf", ["Residential agreement for 123 Sample Street"])

    summary = ingest_evidence_directory(make_session(), evidence_dir)

    assert summary["intake_payload"] == {"has_joint_lease": True}
    assert summary["facts"]["concurrent_filing_eligible"] is False


def test_one_spouses_first_marriage_does_not_answer_for_both(tmp_path, monkeypatch):
    evidence_dir, _ = configure_tmp_ingest(monkeypatch, tmp_path)
    write_text_pdf(evidence_dir / "I-130.pdf", i130_lines())

    summary = ingest_evidence_directory(make_session(), evidence_dir)

    assert "first_marriage_for_both" not in summary["intake_payload"]


def test_unreadable_documents_are_reported_and_do_not_stop_the_import(tmp_path, monkeypatch):
    evidence_dir, _ = configure_tmp_ingest(monkeypatch, tmp_path)
    write_text_pdf(evidence_dir / "I-130.pdf", i130_lines(marriage_date="02/30/2024"))
    write_text_pdf(evidence_dir / "I-485-label-as-date.pdf", i485_lines(date_of_birth="(mm/dd/yyyy)"))
    write_text_pdf(evidence_dir / "I-485-short-name.pdf", i485_lines()[:8])
    write_text_pdf(evidence_dir / "I-485-short-status.pdf", i485_lines()[:45])
    write_text_pdf(evidence_dir / "Locked.pdf", ["secret"], password="fictional")
    (evidence_dir / "Broken.pdf").write_bytes(b"not a PDF")
    write_text_pdf(evidence_dir / "Scans" / "Birth_Certificate.pdf", [""])
    session = make_session()

    summary = ingest_evidence_directory(session, evidence_dir)
    scan = session.exec(
        select(UploadedDocument).where(UploadedDocument.original_filename == "Birth_Certificate.pdf")
    ).one()

    assert summary["documents_scanned"] == 7
    assert summary["documents_without_text"] == ["Broken.pdf", "Locked.pdf", "Scans/Birth_Certificate.pdf"]
    assert "marriage_date" not in summary["intake_payload"]
    assert summary["intake_payload"]["petitioner_first_name"] == "Jordan"
    assert scan.document_language == "unknown"
    assert "needs_translation" not in summary["intake_payload"]


def test_files_with_the_same_name_keep_separate_copies(tmp_path, monkeypatch):
    evidence_dir, upload_dir = configure_tmp_ingest(monkeypatch, tmp_path)
    sources = {year: evidence_dir / year / "tax_returns.pdf" for year in ("2024", "2025")}
    for year, path in sources.items():
        write_text_pdf(path, [f"Return for {year}"])
    session = make_session()

    def uploads_by_year() -> dict[str, UploadedDocument]:
        uploads = session.exec(select(UploadedDocument)).all()
        assert len(uploads) == 2
        return {Path(upload.extracted_fields["source_path"]).parent.name: upload for upload in uploads}

    def assert_each_row_has_its_own_file() -> None:
        for year, upload in uploads_by_year().items():
            assert (upload_dir / upload.stored_filename).read_bytes() == sources[year].read_bytes()

    case_id = UUID(ingest_evidence_directory(session, evidence_dir)["case_id"])
    assert_each_row_has_its_own_file()
    original_ids = {year: upload.id for year, upload in uploads_by_year().items()}

    # Earlier imports stored both under one name.
    shared_name = f"{case_id}-tax_returns.pdf"
    for upload in uploads_by_year().values():
        (upload_dir / upload.stored_filename).replace(upload_dir / shared_name)
        upload.stored_filename = shared_name
    session.commit()
    write_text_pdf(sources["2024"], ["Corrected return for 2024"])

    ingest_evidence_directory(session, evidence_dir, case_id=case_id)

    assert_each_row_has_its_own_file()
    assert {year: upload.id for year, upload in uploads_by_year().items()} == original_ids
    assert {path.name for path in upload_dir.iterdir()} == {
        upload.stored_filename for upload in uploads_by_year().values()
    }


def make_saved_case(session: Session, name: str) -> UUID:
    case = CaseRecord(case_name=name, workflow_type="marriage_concurrent")
    session.add(case)
    session.commit()
    return case.id


def test_import_never_replaces_saved_answers_or_the_case_name(tmp_path, monkeypatch):
    evidence_dir, _ = configure_tmp_ingest(monkeypatch, tmp_path)
    write_text_pdf(evidence_dir / "I-130.pdf", i130_lines())
    write_text_pdf(evidence_dir / "I-131" / "I-131.pdf", ["Travel document"])
    write_text_pdf(evidence_dir / "Sample-Form-I-485.pdf", i485_lines())
    session = make_session()
    case_id = make_saved_case(session, "Smith final packet")
    save_prescreen_answers(session, case_id, {"last_entry_type": "entered_without_inspection"})
    saved = {
        "wants_i765": True,
        "wants_i131": False,
        "household_size": 4,
        "beneficiary_first_name": "Ava",
        "needs_translation": False,
    }
    upsert_intake_step(session, case_id, "basics", saved)
    session.commit()

    for _ in range(2):
        summary = ingest_evidence_directory(session, evidence_dir, case_id=case_id)
        merged = get_merged_case_intake(session, case_id)
        answers = get_i485_state(session, case_id)["answers"]

        assert summary["case_name"] == "Smith final packet"
        assert {key: merged[key] for key in saved} == saved
        assert merged["beneficiary_entered_us_legally"] is False
        assert summary["facts"]["escalation_flags"]["unlawful_entry"] is True
        assert answers["beneficiary_first_name"] == "Ava"
        assert answers["beneficiary_last_arrival_type"] == "without_admission"
        assert answers["beneficiary_last_name"] == "Sample"
        assert summary["kept_saved_answers"]["beneficiary_first_name"] == {"saved": "Ava", "document": "Avery"}


def test_import_keeps_a_newer_answer_over_an_older_i485_page(tmp_path, monkeypatch):
    evidence_dir, _ = configure_tmp_ingest(monkeypatch, tmp_path)
    write_text_pdf(evidence_dir / "Sample-Form-I-485.pdf", i485_lines())
    session = make_session()
    case_id = make_saved_case(session, "Newer answer")
    save_i485_page_answers(
        session, case_id, PAGE_BY_QUESTION_ID["beneficiary_first_name"], {"beneficiary_first_name": "Old"}
    )
    upsert_intake_step(session, case_id, "basics", {"beneficiary_first_name": "New"})
    session.commit()

    ingest_evidence_directory(session, evidence_dir, case_id=case_id)

    assert get_merged_case_intake(session, case_id)["beneficiary_first_name"] == "New"


def test_reimport_reports_corrected_facts_that_a_saved_answer_keeps(tmp_path, monkeypatch):
    evidence_dir, _ = configure_tmp_ingest(monkeypatch, tmp_path)
    write_text_pdf(evidence_dir / "I-130.pdf", i130_lines())
    session = make_session()
    case_id = UUID(ingest_evidence_directory(session, evidence_dir)["case_id"])
    upsert_intake_step(session, case_id, "prescreen", {"marriage_date": "2024-05-15"})
    session.commit()
    write_text_pdf(evidence_dir / "I-130.pdf", i130_lines(marriage_date="05/16/2024"))

    summary = ingest_evidence_directory(session, evidence_dir, case_id=case_id)

    assert get_merged_case_intake(session, case_id)["marriage_date"] == "2024-05-15"
    assert summary["kept_saved_answers"] == {"marriage_date": {"saved": "2024-05-15", "document": "2024-05-16"}}


def test_current_uscis_requirement_map_has_live_i765_and_i693_rules():
    assert USCIS_REQUIREMENT_BY_CHECKLIST_CODE["form_i765"]["accepted_edition"] == "08/21/25"
    assert USCIS_REQUIREMENT_BY_CHECKLIST_CODE["medical_exam_i693"]["accepted_edition"] == "01/20/25"
