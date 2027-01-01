"""Tells whether Lucy has the answers it needs to generate each form."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

from sqlmodel import Session

from app.models.entities import UploadedDocument
from app.services.case_facts import value_is_answered
from app.services.evidence_images import PDF_TYPE, pdf_is_readable
from app.services.form_ingestion import build_form_fill_preview, get_form_state
from app.services.i485 import build_i485_form_fill_preview, get_i485_state
from app.services.upload_links import satisfied_checklist_codes_for_upload
from app.services.uploads import upload_path

# Forms with their own questions, so an upload is only needed when the questions are not answered here.
FORM_KEY_BY_CHECKLIST_CODE = {
    "form_i485": "i485",
    "form_i864": "i864",
    "form_i765": "i765",
    "form_i131": "i131",
    "form_i130": "i130",
    "form_i130a": "i130a",
}


def missing_required_count(session: Session, case_id: UUID, form_key: str) -> int:
    """Returns how many required answers a form still needs."""
    if form_key == "i485":
        return build_i485_form_fill_preview(session, case_id)["missing_required_count"]
    return build_form_fill_preview(session, case_id, form_key)["missing_required_count"]


def form_is_started(session: Session, case_id: UUID, form_key: str) -> bool:
    """Returns whether any answer is saved on a form's own pages."""
    state = get_i485_state(session, case_id) if form_key == "i485" else get_form_state(session, case_id, form_key)
    return value_is_answered(state["answers"])


@dataclass(frozen=True)
class FormSources:
    """Where each form in the packet comes from."""

    # Required answers still missing in Lucy, by checklist code.
    missing: dict[str, int]
    # The uploaded copy used in place of a form Lucy cannot complete, by checklist code.
    uploads: dict[str, UploadedDocument]

    def is_complete(self, code: str) -> bool:
        """Returns whether the packet will hold a complete copy of the form."""
        return code in self.uploads or self.missing.get(code) == 0


def choose_form_sources(session: Session, case_id: UUID, uploads: Iterable[UploadedDocument]) -> FormSources:
    """Decides, for review and the packet alike, whether each form is generated or taken from an upload.

    Lucy's form is used once every required answer is saved. Until then the newest readable upload is used.
    """
    missing = {
        code: missing_required_count(session, case_id, form_key) for code, form_key in FORM_KEY_BY_CHECKLIST_CODE.items()
    }
    newest: dict[str, UploadedDocument] = {}
    for upload in sorted(uploads, key=lambda item: (item.created_at.timestamp(), item.version)):
        path = upload_path(upload)
        code = upload.checklist_item_code
        if code in missing and upload.mime_type == PDF_TYPE and path and path.exists() and pdf_is_readable(path):
            newest[code] = upload
    chosen = {code: upload for code, upload in newest.items() if missing[code]}
    # An uploaded I-130 can include the I-130A. When it is used, its I-130A is too, so that form is not printed twice.
    i130_upload = chosen.get("form_i130")
    if i130_upload and "form_i130a" in satisfied_checklist_codes_for_upload(i130_upload):
        chosen["form_i130a"] = i130_upload
    return FormSources(missing=missing, uploads=chosen)
