from __future__ import annotations

from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.db.session import get_session
from app.main import app
from app.models.entities import CaseRecord, UploadedDocument


def make_session() -> Session:
    # TestClient runs routes in another thread, which must share the one in-memory connection.
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def make_client_session() -> tuple[TestClient, Session]:
    """The caller clears app.dependency_overrides and closes the session."""
    session = make_session()
    app.dependency_overrides[get_session] = lambda: session
    return TestClient(app), session


def create_case(session: Session) -> CaseRecord:
    case = CaseRecord(case_name="Test case", workflow_type="marriage_concurrent")
    session.add(case)
    session.commit()
    session.refresh(case)
    return case


def confirmed_upload(case: CaseRecord, code: str, **fields: Any) -> UploadedDocument:
    """An unsaved row for a confirmed English PDF. No file is written."""
    return UploadedDocument(
        **{
            "case_id": case.id,
            "checklist_item_code": code,
            "original_filename": f"{code}.pdf",
            "stored_filename": f"{uuid4()}-{code}.pdf",
            "mime_type": "application/pdf",
            "file_size": 1234,
            "upload_status": "confirmed",
            "document_type": code,
            "document_language": "english",
            **fields,
        }
    )
