"""Prints a saved case for debugging."""

from __future__ import annotations

import argparse
import json
from typing import Any

from sqlmodel import Session

from app.cli.case_lookup import find_case
from app.db.session import create_db_and_tables, engine
from app.services.case_debug import build_case_debug


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Inspect the saved facts, uploads, checklist, and QA state for a local case."
    )
    parser.add_argument(
        "--case-id",
        default=None,
        help="Case ID to inspect. If omitted, the most recently created case is used.",
    )
    parser.add_argument(
        "--summary",
        action="store_true",
        help="Print a compact summary instead of the full debug payload.",
    )
    return parser


def build_summary(payload: dict[str, Any]) -> dict[str, Any]:
    merged = payload["intake"]["merged"]
    return {
        "case_id": payload["case"]["id"],
        "case_name": payload["case"]["case_name"],
        "status": payload["case"]["status"],
        "readiness": {
            "score": payload["case"]["readiness_score"],
            "label": payload["case"]["readiness_label"],
        },
        "people": payload["people"],
        "key_intake_facts": {
            key: merged.get(key)
            for key in (
                "petitioner_first_name",
                "petitioner_last_name",
                "beneficiary_first_name",
                "beneficiary_last_name",
                "beneficiary_date_of_birth",
                "beneficiary_current_address",
                "beneficiary_current_address_since",
                "beneficiary_current_immigration_status",
                "beneficiary_i94_number",
            )
        },
        "missing_intake_fields": payload["intake"]["missing_fields"],
        "counts": {
            "checklist": len(payload["checklist"]),
            "uploads": len(payload["uploads"]),
            "i485_answers": len(payload["i485_ingestion"]["answers"]),
            "i485_flags": len(payload["i485_ingestion"]["evaluation"]["flags"]),
            "i485_fill_fields": payload["i485_form_fill_preview"]["field_count"],
            "qa_issues": len(payload["qa_issues"]),
            "audit_logs": len(payload["audit_logs"]),
        },
    }


def main() -> None:
    args = build_parser().parse_args()
    create_db_and_tables()
    with Session(engine) as session:
        case = find_case(session, args.case_id)
        if not case:
            raise SystemExit("No case found.")
        payload = build_case_debug(session, case)

    print(json.dumps(build_summary(payload) if args.summary else payload, indent=2))


if __name__ == "__main__":
    main()
