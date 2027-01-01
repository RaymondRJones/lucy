"""Rules and storage for uploaded evidence documents."""

from __future__ import annotations

from pathlib import Path
import re
from uuid import UUID

from sqlmodel import Session, select

from app.core.config import settings
from app.models.entities import UploadedDocument, UploadStatus, utcnow
from app.schemas.common import UploadConfirmRequest, UploadRequestCreate
from app.services.audit import log_action

# Windows limits a whole path to 260 characters by default.
MAX_STORED_NAME_LENGTH = 100
LANGUAGES_NOT_NEEDING_TRANSLATION = {"english", "en", "unknown"}


def upload_path(upload: UploadedDocument) -> Path | None:
    """Returns where an upload is stored, or None when it has no file inside the upload directory."""
    if not upload.stored_filename:
        return None
    upload_dir = settings.upload_dir.resolve()
    path = (upload_dir / upload.stored_filename).resolve()
    return path if path.is_relative_to(upload_dir) else None


def confirmed_uploads(session: Session, case_id: UUID) -> list[UploadedDocument]:
    """Returns a case's confirmed uploads."""
    return list(
        session.exec(
            select(UploadedDocument).where(
                UploadedDocument.case_id == case_id,
                UploadedDocument.upload_status == "confirmed",
            )
        )
    )


def remove_files(paths: list[Path]) -> list[str]:
    """Deletes files and returns the ones that could not be, such as a PDF open in another program."""
    kept: list[str] = []
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            kept.append(str(path))
    return kept


def locked_file_message(error: PermissionError) -> str:
    """Returns what to do about a file that could not be written because another program has it open."""
    name = Path(error.filename).name if error.filename else "A file"
    return f"{name} is open in another program. Close it, for example in your PDF viewer, and try again."


def _safe_filename(name: str) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]", "-", name)
    if len(name) <= MAX_STORED_NAME_LENGTH:
        return name
    extension = Path(name).suffix[:10]
    return name[: MAX_STORED_NAME_LENGTH - len(extension)] + extension


def _requires_translation(document_language: str) -> bool:
    return document_language.lower() not in LANGUAGES_NOT_NEEDING_TRANSLATION


def create_upload_request(session: Session, case_id: UUID, payload: UploadRequestCreate) -> UploadedDocument:
    """Records an expected upload as the next version for its checklist item."""
    existing_versions = list(
        session.exec(
            select(UploadedDocument).where(
                UploadedDocument.case_id == case_id,
                UploadedDocument.checklist_item_code == payload.checklist_item_code,
            )
        )
    )
    upload = UploadedDocument(
        case_id=case_id,
        checklist_item_code=payload.checklist_item_code,
        original_filename=payload.original_filename,
        mime_type=payload.mime_type,
        document_language=payload.document_language,
        requires_translation=_requires_translation(payload.document_language),
        has_translation=payload.has_translation,
        extracted_fields=payload.extracted_fields,
        version=max((upload.version for upload in existing_versions), default=0) + 1,
    )
    session.add(upload)
    log_action(session, case_id, "upload.requested", payload.model_dump())
    session.commit()
    session.refresh(upload)
    return upload


def save_upload_binary(
    session: Session, upload: UploadedDocument, content: bytes, content_type: str | None, filename: str | None
) -> UploadedDocument:
    """Writes the file to the upload directory and marks the upload as received."""
    stored_filename = f"{upload.id}-{_safe_filename(filename or upload.original_filename)}"
    destination = settings.upload_dir / stored_filename
    destination.write_bytes(content)

    upload.stored_filename = stored_filename
    upload.file_size = len(content)
    upload.mime_type = content_type
    upload.upload_status = UploadStatus.uploaded.value
    upload.updated_at = utcnow()
    session.add(upload)
    log_action(session, upload.case_id, "upload.binary_saved", {"upload_id": str(upload.id), "path": str(destination)})
    session.commit()
    session.refresh(upload)
    return upload


def confirm_upload(session: Session, upload: UploadedDocument, payload: UploadConfirmRequest) -> list[str]:
    """Applies the user's review details and confirms the upload. Returns replaced files that could not be deleted."""
    if payload.document_type is not None:
        upload.document_type = payload.document_type
    if payload.document_language is not None:
        upload.document_language = payload.document_language
        upload.requires_translation = _requires_translation(payload.document_language)
    if payload.has_translation is not None:
        upload.has_translation = payload.has_translation
    if payload.extracted_fields is not None:
        upload.extracted_fields = {**upload.extracted_fields, **payload.extracted_fields}
    if payload.extraction_confidence is not None:
        upload.extraction_confidence = payload.extraction_confidence

    replaced = [
        previous
        for previous in list_case_uploads(session, upload.case_id)
        if payload.replace_existing
        and upload.checklist_item_code
        and previous.checklist_item_code == upload.checklist_item_code
        and previous.id != upload.id
    ]
    unused_files = _delete_records(session, replaced)

    upload.upload_status = UploadStatus.confirmed.value
    upload.updated_at = utcnow()
    session.add(upload)
    log_action(session, upload.case_id, "upload.confirmed", {"upload_id": str(upload.id)})
    session.commit()
    return remove_files(unused_files)


def list_case_uploads(session: Session, case_id: UUID) -> list[UploadedDocument]:
    """Returns a case's uploads, newest first."""
    return list(
        session.exec(
            select(UploadedDocument)
            .where(UploadedDocument.case_id == case_id)
            .order_by(UploadedDocument.created_at.desc())
        )
    )


def _delete_records(session: Session, uploads: list[UploadedDocument]) -> list[Path]:
    """Deletes upload records and returns the files to remove once that is committed."""
    removed_ids = {upload.id for upload in uploads}
    paths: list[Path] = []
    for upload in uploads:
        path = upload_path(upload)
        # Imported files with the same name share one stored copy.
        sharing = session.exec(select(UploadedDocument).where(UploadedDocument.stored_filename == upload.stored_filename))
        if path and all(other.id in removed_ids for other in sharing):
            paths.append(path)
        # Earlier versions of Lucy kept a repaired copy of some PDFs.
        repaired = settings.generated_dir / "normalized_uploads" / f"{upload.id}-normalized.pdf"
        if repaired.exists():
            paths.append(repaired)
        log_action(session, upload.case_id, "upload.deleted", {"upload_id": str(upload.id)})
    for upload in uploads:
        session.delete(upload)
    return paths


def delete_upload(session: Session, upload: UploadedDocument) -> list[str]:
    """Deletes the upload's record and its stored file, if any. Returns the files that could not be deleted."""
    unused_files = _delete_records(session, [upload])
    session.commit()
    return remove_files(unused_files)
