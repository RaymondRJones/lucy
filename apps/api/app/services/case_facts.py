"""Derives equivalent case fields and defines when a value counts as answered."""

from __future__ import annotations

from math import isfinite
from typing import Any

LEGAL_ENTRY_TO_ARRIVAL_TYPE = {
    "visa_admitted": "admitted",
    "esta_vwp": "admitted",
    "paroled": "paroled",
}
# The mailing answers include whether that address is also the physical one.
MAILING_SAME_KEY = "beneficiary_mailing_same_as_physical"
ADDRESS_PREFIXES = ("beneficiary_current", "beneficiary_mailing", "petitioner_current", "petitioner_physical")
ADDRESS_PART_SUFFIXES = (
    "address_line1",
    "address_line2",
    "city",
    "address_city",
    "state",
    "address_state",
    "zip",
    "postal_code",
    "address_postal_code",
    "province",
    "country",
    "address_country",
)


def value_is_answered(value: Any) -> bool:
    """Returns whether a value holds an answer.

    This is the one definition of "answered" for the whole app. False and 0 are answers. None, blank
    strings, and lists or dicts holding only those are not, so a form control left blank never
    counts as a response.

    Args:
        value: Any saved answer or case fact.

    Returns:
        True if the value holds at least one real answer.
    """
    if value is None:
        return False
    if isinstance(value, bool):
        return True
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list):
        return any(value_is_answered(entry) for entry in value)
    if isinstance(value, dict):
        return any(value_is_answered(entry) for entry in value.values())
    return True


def decimal_number(value: Any) -> float | None:
    """Returns a saved answer as a number, or None when it is not one."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(str(value).replace("$", "").replace(",", "").strip())
    except ValueError:
        return None
    return number if isfinite(number) else None


def whole_number(value: Any) -> int | None:
    """Returns a saved answer as a whole number, or None when it is not one."""
    number = decimal_number(value)
    return int(number) if number is not None and number.is_integer() else None


def _copy_first(values: dict[str, Any], target: str, *sources: str) -> None:
    if value_is_answered(values.get(target)):
        return
    for source in sources:
        value = values.get(source)
        if value_is_answered(value):
            values[target] = value
            return


def _mirror_pair(values: dict[str, Any], first: str, second: str) -> None:
    _copy_first(values, first, second)
    _copy_first(values, second, first)


def _compose_current_address(values: dict[str, Any]) -> None:
    parts = [
        values.get("beneficiary_current_address_line1"),
        values.get("beneficiary_current_address_line2"),
        values.get("beneficiary_current_city") or values.get("beneficiary_current_address_city"),
        values.get("beneficiary_current_state") or values.get("beneficiary_current_address_state"),
        values.get("beneficiary_current_zip") or values.get("beneficiary_current_address_postal_code"),
    ]
    if not value_is_answered(values.get("beneficiary_current_address")) and any(value_is_answered(part) for part in parts):
        values["beneficiary_current_address"] = ", ".join(
            str(part).strip() for part in parts if value_is_answered(part)
        )


def _copy_physical_to_mailing(values: dict[str, Any]) -> None:
    if values.get(MAILING_SAME_KEY) is not True:
        return
    mailing_street = values.get("beneficiary_mailing_address_line1")
    if value_is_answered(mailing_street) and not same_street(mailing_street, values.get("beneficiary_current_address_line1")):
        return
    for target, sources in {
        "beneficiary_mailing_address_line1": ("beneficiary_current_address_line1",),
        "beneficiary_mailing_address_line2": ("beneficiary_current_address_line2",),
        "beneficiary_mailing_city": ("beneficiary_current_city", "beneficiary_current_address_city"),
        "beneficiary_mailing_state": ("beneficiary_current_state", "beneficiary_current_address_state"),
        "beneficiary_mailing_zip": ("beneficiary_current_zip", "beneficiary_current_address_postal_code"),
        "beneficiary_mailing_country": ("beneficiary_current_country", "beneficiary_current_address_country"),
    }.items():
        _copy_first(values, target, *sources)


def same_street(first: Any, second: Any) -> bool:
    """Whether two street lines name the same street, ignoring case and spacing."""
    return " ".join(str(first or "").lower().split()) == " ".join(str(second or "").lower().split())


def address_keys(prefix: str) -> set[str]:
    """Returns the case facts that describe one address."""
    keys = {f"{prefix}_{suffix}" for suffix in ADDRESS_PART_SUFFIXES}
    if prefix == "beneficiary_current":
        keys.add("beneficiary_current_address")
    if prefix == "beneficiary_mailing":
        keys |= {"beneficiary_mailing_in_care_of", MAILING_SAME_KEY}
    return keys


def merge_case_facts(facts: dict[str, Any], newer: dict[str, Any]) -> None:
    """Updates facts with newer ones, dropping what is left of an address the newer facts replace.

    Otherwise a new street without a unit would keep the old address's apartment number.
    """
    replaced: set[str] = set()
    for prefix in ADDRESS_PREFIXES:
        street_key = f"{prefix}_address_line1"
        old_street, new_street = facts.get(street_key), newer.get(street_key)
        if not value_is_answered(old_street) or not value_is_answered(new_street) or same_street(old_street, new_street):
            continue
        replaced |= address_keys(prefix)
        # A mailing address said to be the physical one moves with it.
        if prefix == "beneficiary_current" and facts.get(MAILING_SAME_KEY) is True:
            replaced |= address_keys("beneficiary_mailing") - {MAILING_SAME_KEY}
    for key in replaced:
        facts.pop(key, None)
    facts.update(newer)


ANSWER_PART_SUFFIXES = ("_address_line2", "_city", "_state", "_zip", "_province", "_postal_code", "_country")


def _address_prefix(question_id: str) -> str | None:
    for suffix in ANSWER_PART_SUFFIXES:
        if question_id.endswith(suffix):
            return question_id.removesuffix(suffix)
    return None


def proposals_for_blank_answers(proposals: list[dict[str, Any]], answers: dict[str, Any]) -> list[dict[str, Any]]:
    """Proposals for unanswered questions, minus the rest of an address the form already has a street for.

    Case facts can merge two addresses under one name, such as the I-485's physical address and the I-130's
    mailing address, so a saved PO Box would otherwise take the apartment number of the physical address.
    """
    kept = []
    for proposal in proposals:
        question_id = proposal["question_id"]
        if value_is_answered(answers.get(question_id)):
            continue
        prefix = _address_prefix(question_id)
        if prefix and value_is_answered(answers.get(f"{prefix}_address_line1")):
            continue
        kept.append(proposal)
    return kept


def _copy_address_object(values: dict[str, Any], source: str, prefix: str) -> None:
    address = values.get(source)
    if not isinstance(address, dict):
        return
    # A different street means a different address, such as a mailing PO Box beside a physical address:
    # filling its blank unit or ZIP from this object would mix the two.
    street = next((address.get(key) for key in ("line1", "street", "street_number_name") if value_is_answered(address.get(key))), None)
    flat_street = values.get(f"{prefix}_address_line1")
    if value_is_answered(flat_street) and value_is_answered(street) and not same_street(flat_street, street):
        return
    for target_suffix, source_keys in {
        "address_line1": ("line1", "street", "street_number_name"),
        "address_line2": ("line2", "unit", "apt", "apartment"),
        "city": ("city",),
        "state": ("state",),
        "zip": ("zip", "postal_code"),
        "country": ("country",),
    }.items():
        for source_key in source_keys:
            value = address.get(source_key)
            if value_is_answered(value):
                _copy_first(values, f"{prefix}_{target_suffix}", source_key)
                if not value_is_answered(values.get(f"{prefix}_{target_suffix}")):
                    values[f"{prefix}_{target_suffix}"] = value
                break


def _compose_petitioner_address(values: dict[str, Any]) -> None:
    # The flat petitioner_current_* facts are a mailing address, so they name the home only when the two are the same.
    if value_is_answered(values.get("petitioner_current_address")):
        return
    prefix = "petitioner_physical"
    if not value_is_answered(values.get("petitioner_physical_address_line1")):
        if values.get("petitioner_mailing_same_as_physical") is not True:
            return
        prefix = "petitioner_current"
    address = {
        key: values[f"{prefix}_{suffix}"]
        for key, suffix in (
            ("line1", "address_line1"),
            ("line2", "address_line2"),
            ("city", "city"),
            ("state", "state"),
            ("zip", "zip"),
            ("province", "province"),
            ("postal_code", "postal_code"),
            ("country", "country"),
        )
        if value_is_answered(values.get(f"{prefix}_{suffix}"))
    }
    if "line1" in address:
        values["petitioner_current_address"] = address


def _carry_old_marriage_place(values: dict[str, Any]) -> None:
    """Reads the prescreen's earlier marriage place answers, which no form used."""
    _copy_first(values, "marriage_place_city", "marriage_city")
    place = values.get("marriage_state_country")
    if isinstance(place, str) and place.count(",") == 1:
        state, country = (part.strip() for part in place.split(","))
        for target, part in (("marriage_place_state", state), ("marriage_place_country", country)):
            if part and not value_is_answered(values.get(target)):
                values[target] = part


def _split_arrival_place(values: dict[str, Any]) -> None:
    place = values.get("beneficiary_last_arrival_place")
    if not isinstance(place, str) or "," not in place:
        return
    city, state = (part.strip() for part in place.split(",", 1))
    if city and not value_is_answered(values.get("beneficiary_last_arrival_city")):
        values["beneficiary_last_arrival_city"] = city
    if state and not value_is_answered(values.get("beneficiary_last_arrival_state")):
        values["beneficiary_last_arrival_state"] = state


def _compose_arrival_place(values: dict[str, Any]) -> None:
    if value_is_answered(values.get("beneficiary_last_arrival_place")):
        return
    parts = [
        str(values.get("beneficiary_last_arrival_city") or "").strip(),
        str(values.get("beneficiary_last_arrival_state") or "").strip(),
    ]
    place = ", ".join(part for part in parts if part)
    if place:
        values["beneficiary_last_arrival_place"] = place


def _derive_happy_path_fields(values: dict[str, Any]) -> None:
    last_entry_type = values.get("beneficiary_last_entry_type")
    if last_entry_type in LEGAL_ENTRY_TO_ARRIVAL_TYPE:
        if not value_is_answered(values.get("beneficiary_last_arrival_type")):
            values["beneficiary_last_arrival_type"] = LEGAL_ENTRY_TO_ARRIVAL_TYPE[last_entry_type]
    elif last_entry_type == "entered_without_inspection":
        if not value_is_answered(values.get("beneficiary_last_arrival_type")):
            values["beneficiary_last_arrival_type"] = "without_admission"

    arrival_type = values.get("beneficiary_last_arrival_type")
    # The earlier combined choice "visa_esta_parole" says the entry was legal, not which kind it was.
    if arrival_type in {"admitted", "paroled"} or last_entry_type == "visa_esta_parole":
        if not value_is_answered(values.get("beneficiary_entered_us_legally")):
            values["beneficiary_entered_us_legally"] = True
    elif arrival_type == "without_admission":
        if not value_is_answered(values.get("beneficiary_entered_us_legally")):
            values["beneficiary_entered_us_legally"] = False
        if not value_is_answered(values.get("unlawful_entry")):
            values["unlawful_entry"] = True

    petitioner_status = values.get("petitioner_citizenship_status")
    case_basis_is_usc_spouse = values.get("case_basis") == "usc_spouse" and (
        not value_is_answered(petitioner_status) or petitioner_status == "us_citizen"
    )
    if case_basis_is_usc_spouse or (
        values.get("relationship_spouse") is True and values.get("petitioner_citizenship_status") == "us_citizen"
    ):
        if not value_is_answered(values.get("i485_family_category")):
            values["i485_family_category"] = "spouse_us_citizen"

    if values.get("relationship_spouse") is True:
        if not value_is_answered(values.get("beneficiary_current_marital_status")):
            values["beneficiary_current_marital_status"] = "married"
        if not value_is_answered(values.get("petitioner_current_marital_status")):
            values["petitioner_current_marital_status"] = "married"
        for target, source in (
            ("beneficiary_spouse1_last_name", "petitioner_last_name"),
            ("beneficiary_spouse1_first_name", "petitioner_first_name"),
            ("beneficiary_spouse1_middle_name", "petitioner_middle_name"),
            ("petitioner_spouse1_last_name", "beneficiary_last_name"),
            ("petitioner_spouse1_first_name", "beneficiary_first_name"),
            ("petitioner_spouse1_middle_name", "beneficiary_middle_name"),
        ):
            _copy_first(values, target, source)
    if values.get("first_marriage_for_both") is True:
        if not value_is_answered(values.get("beneficiary_marriage_count")):
            values["beneficiary_marriage_count"] = 1
        if not value_is_answered(values.get("petitioner_marriage_count")):
            values["petitioner_marriage_count"] = 1

    if values.get("i485_family_category") == "spouse_us_citizen":
        if not value_is_answered(values.get("beneficiary_location")):
            values["beneficiary_location"] = "usa"

    if str(values.get("beneficiary_location") or "").lower() in {"usa", "us", "united_states", "united states"}:
        if not value_is_answered(values.get("beneficiary_ever_in_united_states")):
            values["beneficiary_ever_in_united_states"] = True
        if not value_is_answered(values.get("beneficiary_adjustment_path")):
            values["beneficiary_adjustment_path"] = True
        if not value_is_answered(values.get("beneficiary_current_country")):
            values["beneficiary_current_country"] = "United States"
        if not value_is_answered(values.get("beneficiary_country_of_residence")):
            values["beneficiary_country_of_residence"] = "United States"


def _copy_current_employment_entry(values: dict[str, Any]) -> None:
    history = values.get("beneficiary_employment_history")
    if not isinstance(history, list):
        return
    # The I-485 history marks the current activity with a blank end date, but that date is optional on past jobs too.
    # So the entry must name the current employer, or be the only open entry when no current employer was given.
    open_entries = [
        entry
        for entry in history
        if isinstance(entry, dict) and value_is_answered(entry.get("name")) and not value_is_answered(entry.get("to"))
    ]
    current_name = values.get("beneficiary_current_employer_or_school")
    if value_is_answered(current_name):
        wanted = str(current_name).strip().casefold()
        current = next((entry for entry in open_entries if str(entry["name"]).strip().casefold() == wanted), None)
    else:
        current = open_entries[0] if len(open_entries) == 1 else None
    if current is None:
        return
    if not value_is_answered(current_name):
        values["beneficiary_current_employer_or_school"] = current["name"]
    for target, source_key in {
        "beneficiary_current_employer_address_line1": "line1",
        "beneficiary_current_employer_address_line2": "line2",
        "beneficiary_current_employer_city": "city",
        "beneficiary_current_employer_state": "state",
        "beneficiary_current_employer_zip": "zip",
        "beneficiary_current_employer_country": "country",
        "beneficiary_current_employment_from": "from",
    }.items():
        if not value_is_answered(values.get(target)) and value_is_answered(current.get(source_key)):
            values[target] = current[source_key]


def enrich_case_fact_aliases(values: dict[str, Any]) -> dict[str, Any]:
    """Return a copy with semantically equivalent case-field variants populated."""
    enriched = dict(values)

    _copy_address_object(enriched, "beneficiary_current_address", "beneficiary_current")
    if enriched.get("petitioner_mailing_same_as_physical") is not False:
        _copy_address_object(enriched, "petitioner_current_address", "petitioner_current")
    _compose_petitioner_address(enriched)
    _carry_old_marriage_place(enriched)

    for first, second in (
        ("beneficiary_current_city", "beneficiary_current_address_city"),
        ("beneficiary_current_state", "beneficiary_current_address_state"),
        ("beneficiary_current_zip", "beneficiary_current_address_postal_code"),
        ("beneficiary_current_zip", "beneficiary_current_postal_code"),
        ("beneficiary_current_country", "beneficiary_current_address_country"),
        ("beneficiary_address_since", "beneficiary_current_address_since"),
        ("beneficiary_status_expires_on", "beneficiary_current_status_expires_on"),
        ("beneficiary_ssn", "beneficiary_social_security_number"),
        ("beneficiary_state_province_of_birth", "beneficiary_birth_department"),
        ("petitioner_current_zip", "petitioner_current_address_postal_code"),
        ("petitioner_current_country", "petitioner_current_address_country"),
    ):
        _mirror_pair(enriched, first, second)

    _copy_current_employment_entry(enriched)

    recent_foreign_address = enriched.get("beneficiary_recent_foreign_address")
    if isinstance(recent_foreign_address, dict) and not value_is_answered(enriched.get("beneficiary_state_province_of_birth")):
        birth_city = str(enriched.get("beneficiary_city_of_birth") or "").strip().lower()
        address_city = str(recent_foreign_address.get("city") or "").strip().lower()
        if birth_city and birth_city == address_city:
            province = recent_foreign_address.get("province") or recent_foreign_address.get("state")
            if value_is_answered(province):
                enriched["beneficiary_state_province_of_birth"] = province
                enriched["beneficiary_birth_department"] = province

    _split_arrival_place(enriched)
    _compose_arrival_place(enriched)
    _derive_happy_path_fields(enriched)

    race = enriched.get("beneficiary_race")
    if isinstance(race, list):
        for entry in race:
            if value_is_answered(entry):
                if not value_is_answered(enriched.get("beneficiary_race_primary")):
                    enriched["beneficiary_race_primary"] = entry
                break
    elif value_is_answered(race):
        if not value_is_answered(enriched.get("beneficiary_race_primary")):
            enriched["beneficiary_race_primary"] = race

    if value_is_answered(enriched.get("beneficiary_race_primary")) and not value_is_answered(enriched.get("beneficiary_race")):
        enriched["beneficiary_race"] = [enriched["beneficiary_race_primary"]]

    if value_is_answered(enriched.get("beneficiary_a_number")) and not value_is_answered(enriched.get("beneficiary_has_a_number")):
        enriched["beneficiary_has_a_number"] = True
    if value_is_answered(enriched.get("beneficiary_ssn")) and not value_is_answered(enriched.get("beneficiary_has_ssn")):
        enriched["beneficiary_has_ssn"] = True

    _compose_current_address(enriched)
    _copy_physical_to_mailing(enriched)

    return enriched
