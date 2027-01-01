"""Form I-131 answers that depend on other answers: birth dates for other names, and boxes still blank."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from app.services.case_facts import value_is_answered
from app.services.pdf_fields import as_pdf_date

OTHER_NAME_BIRTH_DATES_ID = "i131_other_names_birth_dates"

# Optional questions whose boxes every applicant fills. Cases saved before this check keep their completion status.
EXPECTED_QUESTION_IDS = (
    "beneficiary_height_feet",
    "beneficiary_height_inches",
    "beneficiary_weight_pounds",
    "beneficiary_phone",
)
# Questions the form asks only after a given answer.
FOLLOW_UP_QUESTION_IDS: dict[tuple[str, bool], tuple[str, ...]] = {
    ("i131_physical_same_as_mailing", False): (
        "beneficiary_physical_address_line1",
        "beneficiary_physical_city",
        "beneficiary_physical_state",
        "beneficiary_physical_zip",
        "beneficiary_physical_country",
    ),
    ("i131_prior_reentry_refugee_document", True): (
        "i131_prior_reentry_refugee_document_date",
        "i131_prior_reentry_refugee_document_disposition",
    ),
    ("i131_prior_advance_parole", True): ("i131_prior_advance_parole_date", "i131_prior_advance_parole_disposition"),
}
# Boxes Lucy has no question for, by the answer that makes them apply.
HAND_FILLED_ITEMS: dict[str, str] = {
    "i131_replacement_request": (
        "Part 4, Items 5-6.b ask for the reason, correction, and receipt number for a replacement document. "
        "Lucy does not ask for these, so write them in."
    ),
    "interpreter_used": "Part 10 must be completed and signed by the interpreter. Lucy leaves it blank.",
    "preparer_used": "Part 11 must be completed and signed by the preparer. Lucy leaves it blank.",
    "additional_information_needed": "You said additional information is needed. Write it in Part 12 before signing.",
}


def other_name_lines(value: Any) -> list[str]:
    """Returns each other name as typed, one per line or separated by semicolons."""
    if not isinstance(value, str):
        return []
    return [line.strip() for line in value.replace(";", "\n").splitlines() if line.strip()]


def _birth_date(line: str) -> str:
    printed = as_pdf_date(line)
    try:
        parsed = datetime.strptime(printed, "%m/%d/%Y").date()
    except ValueError:
        return ""
    return printed if parsed <= date.today() else ""


def other_name_birth_dates(names: list[str], value: Any) -> list[str]:
    """Returns the MM/DD/YYYY birth date for each name, or a blank where none was given.

    Dates match names by line. A blank or unreadable line keeps its place so later dates stay with their own names, and
    more dates than names gives no dates at all, since there is no telling which one is extra.
    """
    lines = str(value or "").replace(";", "\n").rstrip().splitlines()
    if len(lines) > len(names):
        return [""] * len(names)
    dates = [_birth_date(line.strip()) for line in lines]
    return dates + [""] * (len(names) - len(dates))


def unanswered_follow_ups(answers: dict[str, Any]) -> list[str]:
    """Returns the optional questions whose boxes should not be blank given the other answers."""
    question_ids = list(EXPECTED_QUESTION_IDS)
    for (question_id, answer), follow_ups in FOLLOW_UP_QUESTION_IDS.items():
        if answers.get(question_id) is answer:
            question_ids.extend(follow_ups)
    return [question_id for question_id in question_ids if not value_is_answered(answers.get(question_id))]


def other_name_birth_date_message(answers: dict[str, Any]) -> str | None:
    """Returns which other names have no usable birth date, or None when every name has one."""
    names = other_name_lines(answers.get("beneficiary_other_names"))
    dates = other_name_birth_dates(names, answers.get(OTHER_NAME_BIRTH_DATES_ID))
    missing = [name for name, birth_date in zip(names, dates, strict=True) if not birth_date]
    if not missing:
        return None
    return (
        "Form I-131 Part 2, Item 2 asks for the date of birth used with each other name. No usable date was given for: "
        f"{'; '.join(missing)}. Enter one date per line, in the same order as the names, or write it in before signing."
    )


def blank_box_warnings(answers: dict[str, Any], questions: dict[str, dict[str, Any]]) -> list[str]:
    """Returns a warning for each box that prints blank but may need an answer."""
    warnings = []
    birth_date_message = other_name_birth_date_message(answers)
    if birth_date_message:
        warnings.append(birth_date_message)
    blank = [f"{questions[key]['label']} ({questions[key]['pdf_ref']})" for key in unanswered_follow_ups(answers)]
    if blank:
        warnings.append("These Form I-131 boxes are blank and need an answer: " + "; ".join(blank) + ".")
    if not value_is_answered(answers.get("beneficiary_social_security_number")):
        # Form I-131 Instructions, edition 04/22/26, Part 2, Item 10. Checked 2026-12-31.
        warnings.append(
            "Part 2, Item 10 is blank. The Form I-131 instructions say to write N/A if the applicant has no Social Security number."
        )
    if not value_is_answered(answers.get("beneficiary_i94_expiration")):
        warnings.append("Part 2, Item 14 is blank. Check the I-94: if it shows D/S instead of a date, write D/S in the box.")
    warnings.extend(text for question_id, text in HAND_FILLED_ITEMS.items() if answers.get(question_id) is True)
    return warnings
