"""Links uploads to the checklist items they satisfy."""

from __future__ import annotations

from typing import Any

from app.models.entities import UploadedDocument


def infer_satisfied_checklist_codes(
    checklist_item_code: str | None,
    extracted_fields: dict[str, Any] | None = None,
    *,
    has_translation: bool = False,
) -> list[str]:
    """Returns the checklist items a document satisfies."""
    raw_codes = (extracted_fields or {}).get("satisfies_checklist_codes", [])
    codes = [checklist_item_code]
    if isinstance(raw_codes, list):
        codes.extend(code.strip() for code in raw_codes if isinstance(code, str))
    if has_translation and "beneficiary_birth_certificate" in codes:
        codes.append("translation_certification")
    return list(dict.fromkeys(code for code in codes if code))


def satisfied_checklist_codes_for_upload(upload: UploadedDocument) -> list[str]:
    """Returns the checklist items an upload satisfies."""
    return infer_satisfied_checklist_codes(
        upload.checklist_item_code,
        upload.extracted_fields or {},
        has_translation=upload.has_translation,
    )
