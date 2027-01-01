"""Tells whether Lucy has the answers it needs to generate each form."""

from __future__ import annotations

from uuid import UUID

from sqlmodel import Session

from app.services.case_facts import value_is_answered
from app.services.form_ingestion import build_form_fill_preview, get_form_state
from app.services.i485 import build_i485_form_fill_preview, get_i485_state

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


def completed_form_codes(session: Session, case_id: UUID) -> set[str]:
    """Returns the checklist codes of forms with every required answer saved."""
    return {
        code
        for code, form_key in FORM_KEY_BY_CHECKLIST_CODE.items()
        if missing_required_count(session, case_id, form_key) == 0
    }
