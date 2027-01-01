"""Generates and reads a case checklist."""

from __future__ import annotations

from collections import Counter
from typing import Any
from uuid import UUID

from sqlmodel import Session, select

from app.models.entities import CaseChecklistItem, CaseRecord, CaseStatus, utcnow
from app.services.case_facts import value_is_answered
from app.services.form_ingestion import get_form_state
from app.services.intake import derive_case_facts, get_merged_case_intake
from app.services.rules.checklist import ChecklistRuleContext, ChecklistRuleEngine
from app.services.upload_links import satisfied_checklist_codes_for_upload
from app.services.uploads import confirmed_uploads


def _case_facts(session: Session, case_id: UUID) -> dict[str, Any]:
    merged = get_merged_case_intake(session, case_id)
    if merged.get("wants_i131") is None:
        # The packet prints a started I-131 unless the user said no, so its checklist item and fee must follow.
        merged["wants_i131"] = value_is_answered(get_form_state(session, case_id, "i131")["answers"])
    return derive_case_facts(merged)


def _current_upload_counts(session: Session, case_id: UUID) -> dict[str, int]:
    return Counter(
        code for upload in confirmed_uploads(session, case_id) for code in satisfied_checklist_codes_for_upload(upload)
    )


def refresh_checklist_if_present(session: Session, case_id: UUID) -> None:
    """Rebuilds an existing checklist so changed answers add or drop items right away.

    Cases without a checklist are left alone; their checklist is built when the user asks for it.
    """
    has_items = session.exec(select(CaseChecklistItem.id).where(CaseChecklistItem.case_id == case_id)).first()
    if has_items is not None:
        generate_checklist(session, case_id)


def generate_checklist(session: Session, case_id: UUID) -> tuple[list[CaseChecklistItem], dict[str, Any]]:
    """Builds or refreshes a case's checklist from its facts."""
    case = session.get(CaseRecord, case_id)
    if not case:
        raise ValueError("Case not found")

    facts = _case_facts(session, case_id)
    upload_counts = _current_upload_counts(session, case_id)
    existing_items = list(
        session.exec(select(CaseChecklistItem).where(CaseChecklistItem.case_id == case_id))
    )
    existing_by_code = {item.code: item for item in existing_items}
    rule_context = ChecklistRuleContext(
        facts=facts,
        upload_counts=upload_counts,
        existing_status_by_code={item.code: item.completion_status for item in existing_items},
    )
    decisions = ChecklistRuleEngine().evaluate(rule_context)

    for decision in decisions:
        template = decision.template
        item = existing_by_code.get(template.code)
        if not item:
            item = CaseChecklistItem(case_id=case_id, code=template.code)
            session.add(item)

        item.category = template.category
        item.label = template.label
        item.applicability = decision.applicability
        item.owner_role = template.owner_role
        item.description = template.description
        item.why_needed = template.why_needed
        item.what_to_save_now = template.what_to_save_now
        item.conditional_reason = template.conditional_reason
        item.sort_order = decision.sort_order
        item.item_metadata = decision.metadata
        item.completion_status = decision.completion_status
        item.updated_at = utcnow()

    case.status = CaseStatus.checklist_ready.value
    case.updated_at = utcnow()
    session.add(case)
    session.commit()

    return checklist_items(session, case_id), facts


def checklist_items(session: Session, case_id: UUID) -> list[CaseChecklistItem]:
    """Returns a case's checklist items in order."""
    return list(
        session.exec(
            select(CaseChecklistItem)
            .where(CaseChecklistItem.case_id == case_id)
            .order_by(CaseChecklistItem.sort_order.asc())
        )
    )


def get_checklist(session: Session, case_id: UUID) -> tuple[list[CaseChecklistItem], dict[str, Any]]:
    """Returns a case's checklist in order, with its facts."""
    return checklist_items(session, case_id), _case_facts(session, case_id)
