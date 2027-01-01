"""Stores intake steps and merges them into case facts."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from sqlmodel import Session, select

from app.content.admission_classes import PRESCREEN_STATUS_TEXT
from app.models.entities import CaseRecord, IntakeResponse, MarriageRecord, PersonRecord, utcnow
from app.services.case_facts import (
    ADDRESS_PREFIXES,
    MAILING_SAME_KEY,
    address_keys,
    decimal_number,
    enrich_case_fact_aliases,
    merge_case_facts,
    value_is_answered,
    whole_number,
)
from app.services.rules.case_facts import CaseFactsContext, CaseFactsRuleEngine

REQUIRED_FIELDS = {
    "petitioner_first_name": "Petitioner first name",
    "petitioner_last_name": "Petitioner last name",
    "beneficiary_first_name": "Beneficiary first name",
    "beneficiary_last_name": "Beneficiary last name",
    "marriage_date": "Marriage date",
    "first_marriage_for_both": "First marriage confirmation",
    "beneficiary_location": "Beneficiary location",
    "beneficiary_entered_us_legally": "Legal entry confirmation",
    "beneficiary_country_of_birth": "Beneficiary country of birth",
    "household_size": "Household size",
}

COUNTRY_ALIASES = {
    "co": "CO",
    "colombia": "CO",
    "us": "US",
    "usa": "US",
    "united states": "US",
}


COUNTRY_NAMES_BY_CODE = {"CO": "Colombia", "US": "United States"}


def country_name(value: Any) -> Any:
    """Returns a country as forms print it, expanding the codes normalize_country stores."""
    return COUNTRY_NAMES_BY_CODE.get(COUNTRY_ALIASES.get(str(value).strip().lower()), value)


def normalize_country(value: Any) -> str | None:
    """Returns a country in its stored form."""
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    alias = COUNTRY_ALIASES.get(raw.lower())
    if alias:
        return alias
    return raw.upper()


def timestamp_sort_key(value: datetime) -> float:
    """Returns a sortable time. The database returns UTC times without a time zone."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.timestamp()


def _merge_steps(steps: list[IntakeResponse]) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    for step in sorted(steps, key=lambda item: timestamp_sort_key(item.updated_at)):
        merge_case_facts(merged, step.payload)
    return enrich_case_fact_aliases(merged)


def _derive_first_marriage(merged: dict[str, Any]) -> None:
    # An explicit answer always stands, and one spouse's count alone cannot say it is the first for both.
    if value_is_answered(merged.get("first_marriage_for_both")):
        return
    counts = [whole_number(merged.get(key)) for key in ("petitioner_marriage_count", "beneficiary_marriage_count")]
    if any(count is not None and count > 1 for count in counts):
        merged["first_marriage_for_both"] = False
    elif counts == [1, 1]:
        merged["first_marriage_for_both"] = True


def merge_intake_state(steps: list[IntakeResponse]) -> dict[str, Any]:
    """Returns intake answers from saved steps, with later saves winning."""
    merged = _merge_steps(steps)
    _derive_first_marriage(merged)
    for key in ("beneficiary_country_of_birth", "petitioner_country_of_birth"):
        if key in merged:
            merged[key] = country_name(merged[key])
    status = merged.get("beneficiary_current_immigration_status")
    if isinstance(status, str):
        merged["beneficiary_current_immigration_status"] = PRESCREEN_STATUS_TEXT.get(status, status)
    if "country_of_focus" in merged:
        merged["country_of_focus"] = normalize_country(merged["country_of_focus"])
    return merged


def _with_separated_facts(session: Session, step: IntakeResponse) -> IntakeResponse:
    """Returns a form's facts as they are projected now, for a step saved when some facts shared one name.

    Forms I-765 and I-131 saved their mailing address as the current one. Form I-485 saved Item 57 as the I-864 household
    size, one spouse's marriage count as both spouses' first marriage, and left out its mailing address.
    """
    from app.services.form_ingestion import build_form_intake_projection, get_form_state
    from app.services.i485 import build_i485_intake_projection, get_i485_state

    payload = step.payload
    has_mailing = value_is_answered(payload.get("beneficiary_mailing_address_line1"))
    if step.step_key == "i485_projection":
        if not (
            "household_size" in payload
            or "first_marriage_for_both" in payload
            or (payload.get(MAILING_SAME_KEY) is False and not has_mailing)
        ):
            return step
        current = build_i485_intake_projection(get_i485_state(session, step.case_id)["answers"])
    elif step.step_key in {"i765_projection", "i131_projection"}:
        if has_mailing or not value_is_answered(payload.get("beneficiary_current_address_line1")):
            return step
        form_key = step.step_key.removesuffix("_projection")
        current = build_form_intake_projection(form_key, get_form_state(session, step.case_id, form_key)["answers"])
        # Unless the form says the addresses differ, the one it saved is both.
        if current.get(MAILING_SAME_KEY) is not False:
            return step
    else:
        return step
    added = {"public_charge_household_size", *address_keys("beneficiary_mailing")}
    return IntakeResponse(
        id=step.id,
        case_id=step.case_id,
        step_key=step.step_key,
        payload={key: value for key, value in current.items() if key in payload or key in added},
        created_at=step.created_at,
        updated_at=step.updated_at,
    )


def get_case_steps(session: Session, case_id: UUID) -> list[IntakeResponse]:
    """Returns a case's saved intake steps."""
    steps = list(
        session.exec(
            select(IntakeResponse)
            .where(
                IntakeResponse.case_id == case_id,
                ~IntakeResponse.step_key.startswith("i485_ingestion:"),
                ~IntakeResponse.step_key.startswith("form_ingestion:"),
            )
            .order_by(IntakeResponse.updated_at.asc())
        )
    )
    return [_with_separated_facts(session, step) for step in steps]


def get_merged_case_intake(session: Session, case_id: UUID) -> dict[str, Any]:
    """Returns a case's merged intake facts."""
    return merge_intake_state(get_case_steps(session, case_id))


def get_missing_fields(merged: dict[str, Any]) -> list[str]:
    """Returns the required intake fields without an answer."""
    missing: list[str] = []
    for key, label in REQUIRED_FIELDS.items():
        value = merged.get(key)
        if value is None or value == "":
            missing.append(label)
    return missing


def derive_case_facts(merged: dict[str, Any]) -> dict[str, Any]:
    """Returns the facts that decide a case's workflow and checklist."""
    return CaseFactsRuleEngine().evaluate(
        CaseFactsContext(
            merged=merged,
            normalize_country=normalize_country,
        )
    )


def _get_or_create_person(session: Session, case_id: UUID, role: str) -> PersonRecord:
    person = session.exec(
        select(PersonRecord).where(PersonRecord.case_id == case_id, PersonRecord.role == role)
    ).first()
    if person:
        return person
    person = PersonRecord(case_id=case_id, role=role)
    session.add(person)
    session.flush()
    return person


def _get_or_create_marriage(session: Session, case_id: UUID) -> MarriageRecord:
    marriage = session.exec(select(MarriageRecord).where(MarriageRecord.case_id == case_id)).first()
    if marriage:
        return marriage
    marriage = MarriageRecord(case_id=case_id)
    session.add(marriage)
    session.flush()
    return marriage


def _parse_date(value: Any) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def check_case_values(values: dict[str, Any]) -> None:
    """Raises ValueError for an answer the case record cannot hold, before it is saved.

    Imported documents skip this check; the projection leaves out values it cannot read.
    """
    for key in ("household_size", "public_charge_household_size"):
        household_size = values.get(key)
        if value_is_answered(household_size) and (whole_number(household_size) or 0) < 1:
            raise ValueError("Household size must be a whole number of 1 or more.")
    annual_income = values.get("annual_income")
    if value_is_answered(annual_income) and decimal_number(annual_income) is None:
        raise ValueError("Annual income must be a number.")
    marriage_date = values.get("marriage_date")
    if value_is_answered(marriage_date) and _parse_date(marriage_date) is None:
        raise ValueError("Marriage date must be a real date in YYYY-MM-DD format.")


def apply_case_projection(session: Session, case_id: UUID, merged: dict[str, Any]) -> None:
    """Copies merged intake facts onto the case's person and marriage records."""
    case = session.get(CaseRecord, case_id)
    if not case:
        return

    country_of_focus = normalize_country(
        merged.get("country_of_focus") or merged.get("beneficiary_country_of_birth")
    )
    if country_of_focus:
        case.country_of_focus = country_of_focus
    case.petitioner_email = merged.get("petitioner_email", case.petitioner_email)
    case.beneficiary_email = merged.get("beneficiary_email", case.beneficiary_email)
    case.updated_at = utcnow()

    petitioner = _get_or_create_person(session, case_id, "petitioner")
    petitioner.first_name = merged.get("petitioner_first_name", petitioner.first_name)
    petitioner.last_name = merged.get("petitioner_last_name", petitioner.last_name)
    petitioner.email = merged.get("petitioner_email", petitioner.email)
    petitioner.country_of_citizenship = "US"
    petitioner.country_of_birth = normalize_country(
        merged.get("petitioner_country_of_birth") or petitioner.country_of_birth
    )
    if "annual_income" in merged:
        petitioner.annual_income = decimal_number(merged["annual_income"])
    petitioner.employment_status = merged.get("employment_status", petitioner.employment_status)
    petitioner.updated_at = utcnow()

    beneficiary = _get_or_create_person(session, case_id, "beneficiary")
    beneficiary.first_name = merged.get("beneficiary_first_name", beneficiary.first_name)
    beneficiary.last_name = merged.get("beneficiary_last_name", beneficiary.last_name)
    beneficiary.email = merged.get("beneficiary_email", beneficiary.email)
    beneficiary.country_of_birth = normalize_country(
        merged.get("beneficiary_country_of_birth") or beneficiary.country_of_birth
    )
    beneficiary.country_of_citizenship = normalize_country(
        merged.get("beneficiary_country_of_citizenship") or beneficiary.country_of_citizenship
    )
    beneficiary.location = merged.get("beneficiary_location", beneficiary.location)
    beneficiary.entered_us_legally = merged.get(
        "beneficiary_entered_us_legally", beneficiary.entered_us_legally
    )
    beneficiary.current_immigration_status = merged.get(
        "beneficiary_current_immigration_status", beneficiary.current_immigration_status
    )
    beneficiary.updated_at = utcnow()

    marriage = _get_or_create_marriage(session, case_id)
    marriage.marriage_date = _parse_date(merged.get("marriage_date")) or marriage.marriage_date
    marriage.first_marriage_for_both = merged.get(
        "first_marriage_for_both", marriage.first_marriage_for_both
    )
    marriage.has_children = merged.get("has_children", marriage.has_children)
    if "household_size" in merged:
        marriage.household_size = whole_number(merged["household_size"])
    marriage.updated_at = utcnow()


def upsert_intake_step(session: Session, case_id: UUID, step_key: str, payload: dict[str, Any]) -> IntakeResponse:
    """Creates or replaces a saved intake step."""
    step = session.exec(
        select(IntakeResponse).where(IntakeResponse.case_id == case_id, IntakeResponse.step_key == step_key)
    ).first()
    if step:
        step.payload = payload
        step.updated_at = utcnow()
    else:
        step = IntakeResponse(case_id=case_id, step_key=step_key, payload=payload)
        session.add(step)
        session.flush()

    merged = get_merged_case_intake(session, case_id)
    apply_case_projection(session, case_id, merged)
    return step


def save_form_projection(
    session: Session,
    case_id: UUID,
    step_key: str,
    projection: dict[str, Any],
    previous: dict[str, Any],
    *,
    imported: bool = False,
) -> None:
    """Saves the case facts a form implies, without undoing a later correction made elsewhere.

    Args:
        session: The database session.
        case_id: The case the form belongs to.
        step_key: The form's projection step.
        projection: The facts the form's answers imply now.
        previous: The facts they implied before this save. A fact that did not change is not a new correction.
        imported: Whether the new answers were filled in automatically. They then never replace another answer.
    """
    steps = get_case_steps(session, case_id)
    own = next((step for step in steps if step.step_key == step_key), None)
    others = [step for step in steps if step is not own]
    other_facts = _merge_steps(others)
    later_facts = (
        _merge_steps([step for step in others if timestamp_sort_key(step.updated_at) > timestamp_sort_key(own.updated_at)])
        if own
        else {}
    )

    def keeps(key: str) -> bool:
        if not imported and previous.get(key) != projection[key]:
            return True
        return not value_is_answered((later_facts if own and key in own.payload else other_facts).get(key))

    kept = {key for key in projection if keeps(key)}
    for prefix in ADDRESS_PREFIXES:
        street_key = f"{prefix}_address_line1"
        if street_key in projection:
            # An address is kept or dropped whole, so its parts never join another form's street.
            parts = address_keys(prefix) & projection.keys()
            kept = kept | parts if street_key in kept else kept - parts
    upsert_intake_step(session, case_id, step_key, {key: value for key, value in projection.items() if key in kept})
