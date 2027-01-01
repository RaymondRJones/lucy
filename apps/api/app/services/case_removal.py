"""Deletes a case or its payment files from this computer."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import UUID

from sqlmodel import Session, select

from app.core.config import settings
from app.models.entities import (
    AuditLog,
    CaseChecklistItem,
    CaseRecord,
    IntakeResponse,
    Invitation,
    MarriageRecord,
    PersonRecord,
    QAIssue,
    UploadedDocument,
)
from app.services.uploads import remove_files, upload_path

CASE_TABLES = (
    PersonRecord,
    MarriageRecord,
    IntakeResponse,
    CaseChecklistItem,
    UploadedDocument,
    QAIssue,
    Invitation,
    AuditLog,
)


def _packet_has_payment(manifest_path: Path) -> bool:
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        # Without a readable manifest, assume the worst.
        return True
    return any(document.get("section") == "Payment" for document in manifest.get("included_documents", []))


def delete_payment_files(case_id: UUID) -> tuple[int, list[str]]:
    """Deletes a case's generated payment forms and any packet that contains one.

    Returns:
        How many files were deleted, and the paths of any that could not be.
    """
    generated = settings.generated_dir
    paths = [path for form in ("g-1450", "g-1650") for path in generated.glob(f"{case_id}-*{form}.pdf")]
    packet = generated / f"{case_id}-full-packet.pdf"
    manifest = generated / f"{case_id}-full-packet-manifest.json"
    if packet.exists() and _packet_has_payment(manifest):
        # The manifest says the packet holds payment details, so it goes only after the packet does.
        kept = remove_files([*paths, packet])
        deleted = len(paths) + 1 - len(kept)
        if str(packet) not in kept and manifest.exists():
            kept_manifest = remove_files([manifest])
            deleted += 1 - len(kept_manifest)
            kept.extend(kept_manifest)
        return deleted, kept
    kept = remove_files(paths)
    return len(paths) - len(kept), kept


def delete_case(session: Session, case: CaseRecord) -> list[str]:
    """Deletes a case's records, uploaded files, and generated files. Returns the files that could not be deleted."""
    uploads = session.exec(select(UploadedDocument).where(UploadedDocument.case_id == case.id)).all()
    paths = [path for upload in uploads if (path := upload_path(upload))]
    paths.extend(settings.generated_dir / "normalized_uploads" / f"{upload.id}-normalized.pdf" for upload in uploads)
    paths.extend(path for path in settings.generated_dir.glob(f"{case.id}-*") if path.is_file())
    for table in CASE_TABLES:
        for row in session.exec(select(table).where(table.case_id == case.id)):
            session.delete(row)
    session.flush()
    session.delete(case)
    session.commit()
    return remove_files(paths)
