"""Collects everything saved for a case, for debugging."""

from __future__ import annotations

from typing import Any

from sqlmodel import Session, select

from app.models.entities import AuditLog, CaseChecklistItem, CaseRecord, MarriageRecord, PersonRecord, QAIssue
from app.services.i485 import build_i485_form_fill_preview, get_i485_state
from app.services.intake import get_case_steps, get_missing_fields, merge_intake_state
from app.services.uploads import list_case_uploads


def build_case_debug(session: Session, case: CaseRecord) -> dict[str, Any]:
    """Returns a case's saved records, derived I-485 state, and latest audit entries."""
    people = session.exec(select(PersonRecord).where(PersonRecord.case_id == case.id)).all()
    marriage = session.exec(select(MarriageRecord).where(MarriageRecord.case_id == case.id)).first()
    steps = get_case_steps(session, case.id)
    checklist = session.exec(
        select(CaseChecklistItem)
        .where(CaseChecklistItem.case_id == case.id)
        .order_by(CaseChecklistItem.sort_order.asc())
    ).all()
    issues = session.exec(select(QAIssue).where(QAIssue.case_id == case.id).order_by(QAIssue.created_at.asc())).all()
    audit_logs = session.exec(
        select(AuditLog).where(AuditLog.case_id == case.id).order_by(AuditLog.created_at.desc()).limit(50)
    ).all()
    merged = merge_intake_state(steps)
    return {
        "case": case.model_dump(mode="json"),
        "people": [person.model_dump(mode="json") for person in people],
        "marriage": marriage.model_dump(mode="json") if marriage else None,
        "intake": {
            "steps": [step.model_dump(mode="json") for step in steps],
            "merged": merged,
            "missing_fields": get_missing_fields(merged),
        },
        "checklist": [item.model_dump(mode="json") for item in checklist],
        "uploads": [upload.model_dump(mode="json") for upload in list_case_uploads(session, case.id)],
        "i485_ingestion": get_i485_state(session, case.id),
        "i485_form_fill_preview": build_i485_form_fill_preview(session, case.id),
        "qa_issues": [issue.model_dump(mode="json") for issue in issues],
        "audit_logs": [entry.model_dump(mode="json") for entry in audit_logs],
    }
