"""Finds the case a command works on."""

from __future__ import annotations

from uuid import UUID

from sqlmodel import Session, select

from app.models.entities import CaseRecord


def find_case(session: Session, raw_case_id: str | None) -> CaseRecord | None:
    """Returns the case with this ID, or the newest case when no ID is given."""
    if raw_case_id:
        return session.get(CaseRecord, UUID(raw_case_id))
    return session.exec(select(CaseRecord).order_by(CaseRecord.created_at.desc())).first()


def case_or_exit(session: Session, raw_case_id: str | None) -> CaseRecord:
    """Returns the case, or stops the command when there is none."""
    case = find_case(session, raw_case_id)
    if not case:
        raise SystemExit("No case found. Pass --case-id or create/ingest a case first.")
    return case
