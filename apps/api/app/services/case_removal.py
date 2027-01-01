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


def delete_payment_files(case_id: UUID) -> int:
    """Deletes a case's generated payment forms and any packet that contains one. Returns the number of files deleted."""
    generated = settings.generated_dir
    paths = [path for form in ("g-1450", "g-1650") for path in generated.glob(f"{case_id}-*-{form}.pdf")]
    packet = generated / f"{case_id}-full-packet.pdf"
    manifest = generated / f"{case_id}-full-packet-manifest.json"
    if packet.exists() and _packet_has_payment(manifest):
        paths.extend([packet, manifest])
    deleted = 0
    for path in paths:
        if path.exists():
            path.unlink()
            deleted += 1
    return deleted


def delete_case(session: Session, case: CaseRecord) -> None:
    """Deletes a case's records, uploaded files, and generated files."""
    uploads = session.exec(select(UploadedDocument).where(UploadedDocument.case_id == case.id)).all()
    paths = [settings.upload_dir / upload.stored_filename for upload in uploads if upload.stored_filename]
    paths.extend(settings.generated_dir / "normalized_uploads" / f"{upload.id}-normalized.pdf" for upload in uploads)
    paths.extend(path for path in settings.generated_dir.glob(f"{case.id}-*") if path.is_file())
    for path in paths:
        path.unlink(missing_ok=True)
    for table in CASE_TABLES:
        for row in session.exec(select(table).where(table.case_id == case.id)):
            session.delete(row)
    session.flush()
    session.delete(case)
    session.commit()
