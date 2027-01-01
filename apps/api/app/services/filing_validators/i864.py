"""Filing validator for Form I-864."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import UUID

from sqlmodel import Session

from app.content.i864_poverty_guidelines import (
    I864P_GUIDELINES,
    I864P_VERIFIED_ON,
    I864P_VERSION,
    i864p_region_for_state,
    i864p_required_income,
)
from app.models.entities import UploadedDocument
from app.services.case_facts import value_is_answered, whole_number
from app.services.filing_validators.shared import (
    as_bool,
    as_float,
    build_issue,
    confirmed_uploads,
    form_result,
    inspect_template_fields,
    normalize_scalar,
    resolve_sponsor_state,
    template_unavailable_issue,
)
from app.services.form_ingestion import get_form_state
from app.services.intake import derive_case_facts, get_merged_case_intake
from app.services.pdf_fields import normalize_us_state

# Form I-864 instructions, edition 08/24/26, Part 7, Item 10: assets must equal three times the income gap when a U.S.
# citizen sponsors a spouse, and five times otherwise. Verified 2026-12-31,
# https://www.uscis.gov/sites/default/files/document/forms/i-864instr.pdf
ASSET_MULTIPLE_CITIZEN_SPOUSE = 3
ASSET_MULTIPLE_OTHER = 5


def _check_i864_required_fields(*, issues: list[dict[str, Any]], merged: dict[str, Any]) -> dict[str, str]:
    required_fields = {
        "petitioner_first_name": "Sponsor given name",
        "petitioner_last_name": "Sponsor family name",
        "petitioner_current_address": "Sponsor mailing or physical address",
        "annual_income": "Sponsor annual income",
        "employment_status": "Sponsor employment status",
        "household_size": "Household size",
    }
    for field_key, label in required_fields.items():
        if value_is_answered(merged.get(field_key)):
            continue
        issues.append(
            build_issue(
                form_code="form_i864",
                severity="blocking",
                code=f"form_i864_{field_key}_missing_required",
                title="Required I-864 sponsor fact is missing",
                description=(
                    f"{label} is missing from the case record. USCIS Form I-864 review depends on complete "
                    "sponsor identity, household, and income facts."
                ),
                source="case_intake",
                field_key=field_key,
            )
        )
    return required_fields


def _money(value: float) -> str:
    return f"${value:,.0f}"


def _low_income_issue(
    *,
    answers: dict[str, Any],
    active_duty: bool,
    household_size: int,
    income: float,
    is_us_citizen: bool,
    required_income: int,
) -> dict[str, Any]:
    member_count = whole_number(answers.get("i864_household_members_combining_income_count")) or 0
    # Item 15 often repeats the sponsor's own income, so it counts only when Item 7 lists someone else's income.
    household_income = as_float(answers.get("i864_household_income")) if member_count > 0 else None
    counted_income = max(income, household_income or 0)
    assets = as_float(answers.get("i864_total_assets")) or 0
    multiple = ASSET_MULTIPLE_CITIZEN_SPOUSE if is_us_citizen else ASSET_MULTIPLE_OTHER
    assets_needed = multiple * (required_income - counted_income)

    comparison = (
        f"The sponsor's saved income of {_money(income)} is below {_money(required_income)}, the USCIS guideline for a "
        f"household of {household_size} (Form I-864P, {100 if active_duty else 125}% column, checked {I864P_VERIFIED_ON})."
    )
    if assets_needed <= 0:
        severity = "recommended"
        next_step = (
            f"The saved household income of {_money(counted_income)} meets it. Check that the packet has proof of that "
            "income and a signed Form I-864A from each household member who is contributing. The immigrating spouse "
            "usually does not need Form I-864A unless children are immigrating too."
        )
    elif assets >= assets_needed:
        severity = "recommended"
        next_step = (
            f"The saved assets of {_money(assets)} are at least {multiple} times the gap, so they may make up for it. "
            "Check that the packet has proof of who owns the assets and what they are worth."
        )
    else:
        # A joint sponsor can resolve this and Lucy cannot record one, so it must not lock printing.
        severity = "important"
        next_step = (
            "This can often be resolved. USCIS may also count assets, the immigrating spouse's or a household "
            "member's income, or a joint sponsor who files their own Form I-864. If you are using assets or a household "
            "member's income, add them on the Form I-864 page. Lucy cannot record a joint sponsor yet, so add that "
            "person's signed Form I-864 and proof of income to the printed packet yourself."
        )
    return build_issue(
        form_code="form_i864",
        severity=severity,
        code="form_i864_income_below_i864p_guideline",
        title="Sponsor income is below the I-864P guideline",
        description=f"{comparison} {next_step}",
        source="case_intake",
        field_key="annual_income",
        expected=required_income,
        actual=income,
    )


def _check_i864_income_and_household(
    *, answers: dict[str, Any], issues: list[dict[str, Any]], merged: dict[str, Any]
) -> tuple[bool, str, int | None]:
    income = merged.get("annual_income")
    income_value = as_float(income)
    # Zero is a real answer: an unemployed sponsor still files Form I-864.
    if value_is_answered(income) and (income_value is None or income_value < 0):
        income_value = None
        issues.append(
            build_issue(
                form_code="form_i864",
                severity="blocking",
                code="form_i864_income_invalid",
                title="Sponsor income must be zero or more",
                description="The saved annual income value is not usable for I-864 review.",
                source="case_intake",
                field_key="annual_income",
                actual=income,
            )
        )
    household_size = whole_number(merged.get("household_size"))
    if household_size is not None and household_size < 2:
        issues.append(
            build_issue(
                form_code="form_i864",
                severity="blocking",
                code="form_i864_household_size_invalid",
                title="I-864 household size is too low",
                description=(
                    "For this marriage-based case, household size should include at least the sponsor and "
                    "the intending immigrant."
                ),
                source="case_intake",
                field_key="household_size",
                expected="2 or more",
                actual=household_size,
            )
        )

    sponsor_state = resolve_sponsor_state(merged)
    physical_state = answers.get("petitioner_physical_state")
    if answers.get("i864_physical_same_as_mailing") is False and value_is_answered(physical_state):
        sponsor_state = normalize_us_state(physical_state).upper()
    known_region = i864p_region_for_state(sponsor_state)
    region = known_region or "contiguous"
    active_duty = as_bool(
        answers.get("spouse_us_military")
        or merged.get("sponsor_active_duty_sponsoring_spouse_or_child")
        or merged.get("petitioner_active_duty_sponsoring_spouse_or_child")
    )
    if household_size is None:
        return active_duty, region, None

    required_by_region = {
        name: i864p_required_income(
            household_size, region=name, active_duty_sponsoring_spouse_or_child=active_duty
        )
        for name in I864P_GUIDELINES
    }
    required_income = required_by_region[region]
    if income_value is None:
        return active_duty, region, required_income
    if income_value < required_income:
        issues.append(
            _low_income_issue(
                answers=answers,
                active_duty=active_duty,
                household_size=max(household_size, 2),
                income=income_value,
                is_us_citizen=derive_case_facts(merged)["petitioner_is_us_citizen"],
                required_income=required_income,
            )
        )
    elif known_region is None and income_value < max(required_by_region.values()):
        # The state matters only when the income passes one region's guideline and not another's.
        issues.append(
            build_issue(
                form_code="form_i864",
                severity="recommended",
                code="form_i864_sponsor_state_not_confirmed",
                title="Sponsor state should be confirmed for I-864P income review",
                description=(
                    "The saved income meets the I-864P guideline for the 48 contiguous states, but not the higher "
                    "guideline for Alaska or Hawaii. Confirm the sponsor does not live in Alaska or Hawaii."
                ),
                source="case_intake",
                field_key="petitioner_current_state",
                expected="A U.S. state or territory abbreviation",
                actual=sponsor_state,
            )
        )
    return active_duty, region, required_income


def _check_i864_tax_employment_and_fees(
    *,
    issues: list[dict[str, Any]],
    merged: dict[str, Any],
    uploads: list[UploadedDocument],
) -> None:
    has_tax_upload = any(upload.checklist_item_code == "sponsor_tax_return" for upload in uploads)
    has_tax_explanation = value_is_answered(
        merged.get("sponsor_tax_return_explanation") or merged.get("sponsor_not_required_to_file_tax_explanation")
    )
    if not has_tax_upload and not has_tax_explanation:
        issues.append(
            build_issue(
                form_code="form_i864",
                severity="blocking",
                code="form_i864_tax_evidence_missing_required",
                title="I-864 tax evidence or no-filing explanation is missing",
                description=(
                    "USCIS lists the sponsor's most recent federal income tax return with related evidence, "
                    "or a statement/evidence explaining why the sponsor was not required to file, as required "
                    "initial evidence for Form I-864."
                ),
                source="case_intake",
                field_key="sponsor_tax_return",
            )
        )

    if normalize_scalar(merged.get("employment_status")) not in {None, "unemployed", "none"}:
        has_pay_stub_upload = any(upload.checklist_item_code == "sponsor_pay_stubs" for upload in uploads)
        has_employment_letter_upload = any(
            upload.checklist_item_code == "employment_verification_letter" for upload in uploads
        )
        if not has_pay_stub_upload and not has_employment_letter_upload:
            issues.append(
                build_issue(
                    form_code="form_i864",
                    severity="recommended",
                    code="form_i864_current_income_support_recommended",
                    title="Current income support is recommended",
                    description=(
                        "The sponsor is marked as employed, but no pay stubs or employment verification letter "
                        "upload is confirmed. Current income evidence can help support the I-864 review."
                    ),
                    source="case_intake",
                    field_key="employment_status",
                )
            )

    if merged.get("reviewed_current_fees") is not True:
        issues.append(
            build_issue(
                form_code="form_i864",
                severity="recommended",
                code="form_i864_fee_review_not_confirmed",
                title="Current USCIS fee review is not confirmed",
                description="Confirm the current USCIS fee schedule before mailing the packet.",
                source="case_intake",
                field_key="reviewed_current_fees",
            )
        )


class I864FilingValidator:
    form_code = "form_i864"

    def validate(self, session: Session, case_id: UUID, template_path: Path | None) -> dict[str, Any]:
        merged = get_merged_case_intake(session, case_id)
        answers = get_form_state(session, case_id, "i864")["answers"]
        # I-485 Item 57 is saved under the same key and can count fewer people, so the I-864's own answer wins.
        if value_is_answered(answers.get("household_size")):
            merged["household_size"] = answers["household_size"]
        template_fields, template_error = inspect_template_fields(template_path)
        uploads = confirmed_uploads(session, case_id)
        issues: list[dict[str, Any]] = []

        if template_error:
            issues.append(template_unavailable_issue("form_i864", "I-864", template_error))

        # The I-864 page saves the address in parts, and the I-485 page or an older case saves it as one value.
        saved_facts = {
            **merged,
            "petitioner_current_address": merged.get("petitioner_current_address")
            or merged.get("petitioner_current_address_line1"),
        }
        required_fields = _check_i864_required_fields(issues=issues, merged=saved_facts)

        active_duty, region, required_income = _check_i864_income_and_household(
            answers=answers, issues=issues, merged=merged
        )

        _check_i864_tax_employment_and_fees(issues=issues, merged=merged, uploads=uploads)

        return form_result(
            form_code="form_i864",
            issues=issues,
            field_count=sum(1 for key in required_fields if value_is_answered(saved_facts.get(key))),
            required_field_count=len(required_fields),
            template_field_count=len(template_fields),
            template_path=template_path,
            metadata={
                "validator_level": "sponsor_preflight",
                "note": "This pass checks core sponsor facts, I-864P income threshold, and required tax evidence.",
                "i864p_version": I864P_VERSION,
                "i864p_region": region,
                "i864p_region_label": I864P_GUIDELINES[region]["label"],
                "i864p_required_income": required_income,
                "i864p_threshold_pct": 100 if active_duty else 125,
            },
        )
