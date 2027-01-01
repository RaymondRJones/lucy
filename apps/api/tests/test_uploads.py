from __future__ import annotations

from case_helpers import create_case, make_client_session

from app.core.config import settings
from app.main import app


def test_upload_request_reports_large_local_mvp_limit():
    client, session = make_client_session()
    try:
        case = create_case(session)

        response = client.post(
            f"/api/v1/cases/{case.id}/uploads/request",
            json={
                "checklist_item_code": "photos_together",
                "original_filename": "Relationship Evidence Photo Album.pdf",
                "mime_type": "application/pdf",
                "document_language": "english",
                "has_translation": False,
            },
        )

        assert response.status_code == 201
        assert response.json()["max_upload_size_mb"] == settings.max_upload_size_mb == 100
    finally:
        app.dependency_overrides.clear()
