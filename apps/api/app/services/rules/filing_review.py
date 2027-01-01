"""Turns filing validator findings into QA issues, leaving out what QA already reports."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import TYPE_CHECKING, Any

from app.models.entities import QAIssue
from app.services.filing_validation import validate_case_filings
from app.services.form_ingestion import get_form_state

if TYPE_CHECKING:
    from app.services.rules.qa import QARuleContext

# A finding that several forms share is reported once, on the first of these that has it.
FORM_ORDER = ("form_i485", "form_i130", "form_i130a", "form_i765", "form_i131", "form_i864", "form_g1145")

# About the case rather than one form, so they apply even when the checklist leaves Form I-130 out.
# Each is skipped when a saved form answer already raised one of the flags named here.
SCOPE_FINDINGS = {
    "form_i130_petitioner_not_us_citizen_standard_path": {
        "covered_by": ("_outside_niche_spouse_not_us_citizen_", "_outside_niche_petitioner_status_"),
        "title": "The petitioner is not a U.S. citizen",
        "description": (
            "Lucy prepares packets only for a petitioner who is a U.S. citizen. If this answer is wrong, correct it. "
            "If it is right, this packet does not fit the case."
        ),
    },
    "form_i130_adjustment_path_not_confirmed": {
        "covered_by": ("_outside_niche_consular_processing_",),
        "title": "The case is not set up for adjustment of status in the United States",
        "description": (
            "Lucy prepares packets only for a beneficiary who is in the United States and will adjust status here. If "
            "the saved location or Form I-130 answer is wrong, correct it. If it is right, this packet does not fit "
            "the case."
        ),
    },
}
# About the case's facts, so they apply even when an uploaded copy of the form is used.
CASE_FINDINGS = {"form_i864_income_below_i864p_guideline"}
# About the copy Lucy would print, so a usable uploaded copy settles them.
PRINTED_COPY_FINDINGS = {
    "form_i130_class_of_admission_not_offered",
    "form_i864_income_invalid",
    "form_i864_household_size_invalid",
    "form_i864_sponsor_state_not_confirmed",
}
# G-1145 only asks for an e-notification, so a bad contact detail is never a reason to hold the packet.
G1145_FINDINGS = {"form_g1145_email_invalid", "form_g1145_mobile_phone_incomplete"}
# QA already compares the other extracted facts with intake.
UPLOAD_MISMATCH_FIELDS = {"marriage_date", "beneficiary_a_number"}

ADDRESS_FACTS = {
    "beneficiary_current_address_line1": "Beneficiary street address",
    "beneficiary_current_city": "Beneficiary city",
    "beneficiary_current_state": "Beneficiary state",
    "beneficiary_current_zip": "Beneficiary ZIP code",
}
# Facts that should read the same on every form. Left out are lists and free text, which forms store in different
# shapes, contact details, which may differ, and yes/no answers that combine several questions.
COMPARED_FACTS = {
    "petitioner_last_name": "Petitioner family name",
    "petitioner_first_name": "Petitioner given name",
    "petitioner_middle_name": "Petitioner middle name",
    "petitioner_date_of_birth": "Petitioner date of birth",
    "petitioner_country_of_birth": "Petitioner country of birth",
    "petitioner_citizenship_status": "Petitioner citizenship status",
    "beneficiary_a_number": "Beneficiary A-Number",
    "beneficiary_last_name": "Beneficiary family name",
    "beneficiary_first_name": "Beneficiary given name",
    "beneficiary_middle_name": "Beneficiary middle name",
    "beneficiary_sex": "Beneficiary sex",
    "beneficiary_date_of_birth": "Beneficiary date of birth",
    "beneficiary_city_of_birth": "Beneficiary city of birth",
    "beneficiary_country_of_birth": "Beneficiary country of birth",
    "beneficiary_country_of_citizenship": "Beneficiary country of citizenship",
    "beneficiary_passport_number": "Beneficiary passport number",
    "beneficiary_passport_expiration": "Beneficiary passport expiration date",
    "beneficiary_passport_country": "Beneficiary passport country",
    "beneficiary_last_arrival_date": "Beneficiary date of last arrival",
    "beneficiary_class_of_admission": "Beneficiary class of admission",
    "beneficiary_i94_number": "Beneficiary I-94 number",
    "beneficiary_address_since": "Beneficiary current address start date",
    "beneficiary_current_marital_status": "Beneficiary marital status",
    "beneficiary_marriage_count": "Number of times the beneficiary has been married",
    "marriage_date": "Marriage date",
    "marriage_place_city": "Marriage city",
    "marriage_place_state": "Marriage state or province",
    "marriage_place_country": "Marriage country",
    "parent1_last_name": "Beneficiary parent 1 family name",
    "parent1_first_name": "Beneficiary parent 1 given name",
    "parent1_date_of_birth": "Beneficiary parent 1 date of birth",
    "parent1_country_of_birth": "Beneficiary parent 1 country of birth",
    "parent2_last_name": "Beneficiary parent 2 family name",
    "parent2_first_name": "Beneficiary parent 2 given name",
    "parent2_date_of_birth": "Beneficiary parent 2 date of birth",
    "parent2_country_of_birth": "Beneficiary parent 2 country of birth",
    **ADDRESS_FACTS,
}


class FilingReview:
    """Selects and words the validator findings that add something to a case's review."""

    def __init__(self, context: QARuleContext, reported_codes: Iterable[str]) -> None:
        self._context = context
        self._reported_codes = set(reported_codes)
        self._sources = context.facts["form_sources"]
        self._started = context.facts["started_form_codes"]
        self._applicable = {item.code for item in context.items if item.applicability != "not_applicable"}
        self._seen: set[tuple[str, Any]] = set()

    def issues(self) -> list[QAIssue]:
        """Returns the QA issues, listing a problem that several forms share once."""
        # Form I-130 always runs because its validator holds the scope findings.
        codes = [code for code in FORM_ORDER if code in self._applicable or code == "form_i130"]
        report = validate_case_filings(self._context.session, self._context.case_id, form_codes=codes)
        return [issue for form in report["forms"] for issue in self._form_issues(form["form_code"], form["issues"])]

    def _form_issues(self, form_code: str, findings: list[dict[str, Any]]) -> Iterator[QAIssue]:
        for finding in findings:
            scope = SCOPE_FINDINGS.get(finding["code"])
            if scope and not any(flag in code for code in self._reported_codes for flag in scope["covered_by"]):
                yield self._issue(finding, title=scope["title"], description=scope["description"])
        if form_code not in self._applicable:
            return
        prints_lucy_copy = self._prints_lucy_copy(form_code)
        if prints_lucy_copy:
            yield from self._low_confidence_issue(form_code, findings)
        for finding in findings:
            code = finding["code"]
            if code in CASE_FINDINGS or (code in PRINTED_COPY_FINDINGS and prints_lucy_copy):
                yield self._issue(finding)
            elif code in G1145_FINDINGS and prints_lucy_copy:
                yield self._issue(finding, severity="recommended")
            elif code.endswith("_five_year_address_history_missing"):
                # Until a form is started, QA's own intake check covers this.
                if prints_lucy_copy and form_code in self._started and self._is_new("history"):
                    yield self._issue(finding)
            elif code.endswith("_state_country_mismatch"):
                if self._is_new("address", finding["actual"]):
                    yield self._state_country_issue(finding)
            elif code.endswith(("_source_of_truth_mismatch", "_cross_form_mismatch")):
                yield from self._fact_mismatch_issue(finding)
            elif code.endswith("_uploaded_document_mismatch") and finding["field_key"] in UPLOAD_MISMATCH_FIELDS:
                yield self._uploaded_mismatch_issue(finding)

    def _prints_lucy_copy(self, form_code: str) -> bool:
        if form_code == "form_g1145":
            return not self._context.upload_map.get(form_code)
        return form_code not in self._sources.uploads

    def _is_new(self, topic: str, value: Any = None) -> bool:
        if (topic, value) in self._seen:
            return False
        self._seen.add((topic, value))
        return True

    def _fact_mismatch_issue(self, finding: dict[str, Any]) -> Iterator[QAIssue]:
        field_key = finding["field_key"]
        if field_key not in COMPARED_FACTS:
            return
        # The I-485 validator reports its own value as "actual". The others report the I-485 value as "expected".
        i485_value, other_value = finding["actual"], finding["expected"]
        if finding["code"].endswith("_cross_form_mismatch"):
            i485_value, other_value = other_value, i485_value
        if field_key in ADDRESS_FACTS and self._is_mailing_value(other_value):
            return
        if not self._is_new("fact", field_key):
            return
        yield self._issue(
            finding,
            title=f"{COMPARED_FACTS[field_key]} differs between forms",
            description=(
                f"Form I-485 has '{i485_value}', but your other saved answers have '{other_value}'. "
                "Correct whichever is wrong so every form shows the same information."
            ),
        )

    def _is_mailing_value(self, value: Any) -> bool:
        # Forms I-765 and I-131 save their mailing address as the shared current address, so a mailing PO Box there
        # does not conflict with the physical address on Form I-485.
        return any(
            str(answer).strip().casefold() == str(value).strip().casefold()
            for form_key in ("i765", "i131")
            for key, answer in get_form_state(self._context.session, self._context.case_id, form_key)["answers"].items()
            if key.startswith("beneficiary_mailing_")
        )

    def _uploaded_mismatch_issue(self, finding: dict[str, Any]) -> QAIssue:
        return self._issue(
            finding,
            title=f"{COMPARED_FACTS[finding['field_key']]} does not match the uploaded form",
            description=(
                f"Your saved answers have '{finding['expected']}', but the uploaded form shows '{finding['actual']}'. "
                "Correct whichever is wrong before filing."
            ),
        )

    def _state_country_issue(self, finding: dict[str, Any]) -> QAIssue:
        name = finding["field_key"].removesuffix("_country").replace("_", " ")
        return self._issue(
            finding,
            description=(
                f"The {name} answer pairs a U.S. state with another country: {finding['actual']}. Correct whichever is "
                "wrong. If it is a foreign province that shares a state's abbreviation, no change is needed."
            ),
        )

    def _low_confidence_issue(self, form_code: str, findings: list[dict[str, Any]]) -> Iterator[QAIssue]:
        count = sum(finding["code"].endswith("_low_confidence") for finding in findings)
        if count:
            yield self._context.dependencies.build_issue(
                self._context.case_id,
                "important",
                f"{form_code}_low_confidence_answers",
                f"{count} imported I-485 {'answer needs' if count == 1 else 'answers need'} checking",
                "These were read from an uploaded PDF and may be wrong. Open the I-485 form page, compare them with the "
                "original, and save each page to confirm.",
                form_code,
            )

    def _issue(
        self,
        finding: dict[str, Any],
        *,
        severity: str | None = None,
        title: str | None = None,
        description: str | None = None,
    ) -> QAIssue:
        return self._context.dependencies.build_issue(
            self._context.case_id,
            severity or finding["severity"],
            finding["code"],
            title or finding["title"],
            description or finding["description"],
            finding["form_code"],
        )
