from __future__ import annotations

from functools import partial
from pathlib import Path
from uuid import uuid4

from pypdf import PdfReader
import pytest

from app.cli.seed_happy_path import _answer_for_question, sample_answers
from app.cli.seed_packet_scenarios import SCENARIOS, _scenario_answers
from app.content.admission_classes import I130_CLASS_OF_ADMISSION_CODES
from app.content.family_questionnaires import all_i130_questions, all_i130a_questions
from app.content.supplemental_forms import all_supplemental_form_questions, get_supplemental_form_config
from app.services.case_facts import enrich_case_fact_aliases, value_is_answered
from app.services.family_pdf import (
    G1145_PHONE_LEFT_BLANK_WARNING,
    I130_CHECKBOX_FIELD_MAP,
    I130_CLASS_NOT_OFFERED_WARNING,
    I130A_FOREIGN_ADDRESS_FIELD_MAP,
    build_g1145_pdf_field_payload,
    build_i130_pdf_field_payload,
    build_i130a_pdf_field_payload,
    generate_g1145_pdf,
    generate_i130_pdf,
)
from app.services.form_ingestion import build_form_answer_proposals_from_case_data, evaluate_form_answers
from app.services.form_pdf import (
    NON_PDF_CONTROL_QUESTIONS,
    OTHER_NAME_MAPPINGS,
    build_form_pdf_field_payload,
    generate_form_pdf_from_answers,
)
from app.services.i485_pdf import build_i485_pdf_field_payload
from app.services.pdf_fields import (
    add_unit_fields,
    employment_continuation_line,
    template_field_names,
)


def _available(form: str) -> set[str]:
    return template_field_names(PdfReader(f"blank-immigration-documents/{form}.pdf"))


@pytest.mark.parametrize(
    ("form_key", "template", "first_row"),
    [
        ("i765", "i-765", ("Line2a_FamilyName[0]", "Line2b_GivenName[0]", "Line2c_MiddleName[0]")),
        ("i131", "i-131", ("Part2_Line2_FamilyName1[0]", "Part2_Line2_GivenName1[0]", "Part2_Line2_MiddleName1[0]")),
    ],
)
def test_other_names_reach_the_supplemental_forms(form_key: str, template: str, first_row: tuple[str, str, str]) -> None:
    payload = build_form_pdf_field_payload(
        form_key, {"beneficiary_other_names": "Rivera, Ana Maria\nAna Lopez"}, _available(template)
    )

    assert [payload.text_values[field] for field in first_row] == ["Rivera", "Ana", "Maria"]
    # Without a comma the family name cannot be told apart, so it goes to additional information as written.
    assert "Ana Lopez" in payload.text_values[OTHER_NAME_MAPPINGS[form_key].continuation_slots[0][3]]
    assert payload.missing_template_fields == []
    assert payload.unmapped_answered_questions == []


def _i131_warnings(answers: dict, tmp_path: Path) -> str:
    return "\n".join(
        generate_form_pdf_from_answers(
            case_id=uuid4(), form_key="i131", answers=answers, output_path=tmp_path / "i131.pdf"
        ).warnings
    )


@pytest.mark.parametrize(
    ("dates", "expected_rows", "names_without_date"),
    [
        # The same date as the applicant's current one prints like any other.
        ("1990-07-19\n07/09/1990", ["07/19/1990", "07/09/1990"], []),
        ("1990-07-19", ["07/19/1990", None], ["Lopez, Ana"]),
        ("unknown\n07/09/1990", [None, "07/09/1990"], ["Rivera, Ana"]),
        ("\n07/09/1990", [None, "07/09/1990"], ["Rivera, Ana"]),
        ("19/07/1990\n01/01/2999", [None, None], ["Rivera, Ana", "Lopez, Ana"]),
        # With an extra date there is no telling which name each belongs to.
        ("07/19/1990\n07/09/1990\n07/08/1990", [None, None], ["Rivera, Ana", "Lopez, Ana"]),
        ("", [None, None], ["Rivera, Ana", "Lopez, Ana"]),
    ],
)
def test_i131_other_name_birth_dates(
    dates: str, expected_rows: list[str | None], names_without_date: list[str], tmp_path: Path
) -> None:
    answers = {
        "beneficiary_date_of_birth": "1990-07-19",
        "beneficiary_other_names": "Rivera, Ana\n\nLopez, Ana",
        "i131_other_names_birth_dates": dates,
    }
    payload = build_form_pdf_field_payload("i131", answers, _available("i-131"))
    flags = [flag for flag in evaluate_form_answers("i131", answers)["flags"] if flag["question_id"] == "i131_other_names_birth_dates"]
    warnings = _i131_warnings(answers, tmp_path)

    assert [payload.text_values.get(f"Part2_Line2_DateOfBirth{row}[0]") for row in (1, 2)] == expected_rows
    assert payload.missing_template_fields == []
    if names_without_date:
        assert f"No usable date was given for: {'; '.join(names_without_date)}." in warnings
        assert [flag["severity"] for flag in flags] == ["important"]
    else:
        assert "No usable date" not in warnings
        assert flags == []


def test_i131_names_past_the_rows_keep_their_birth_dates_in_part_12() -> None:
    answers = {
        "beneficiary_other_names": "Rivera, Ana\nAna Lopez\nGil, Ana\nSoto, Ana\nMora, Ana",
        "i131_other_names_birth_dates": "01/01/1990\n01/02/1990\n01/03/1990\n01/04/1990\n01/05/1990",
    }
    payload = build_form_pdf_field_payload("i131", answers, _available("i-131"))
    rows = [
        (payload.text_values[f"Part2_Line2_FamilyName{row}[0]"], payload.text_values[f"Part2_Line2_DateOfBirth{row}[0]"])
        for row in (1, 2, 3)
    ]
    part_12 = payload.text_values["Part12_Line3_AdditionalInfo[0]"].replace("\n", " ")

    assert rows == [("Rivera", "01/01/1990"), ("Gil", "01/03/1990"), ("Soto", "01/04/1990")]
    assert part_12 == "Ana Lopez (date of birth 01/02/1990); Mora, Ana (date of birth 01/05/1990)"
    assert payload.unmapped_answered_questions == []


def test_i131_refugee_question_is_required_and_a_yes_is_outside_the_standard_case() -> None:
    questions = {question["id"]: question for question in all_supplemental_form_questions("i131")}
    assert questions["i131_refugee_status"]["required"] is True

    for answer, box in ((True, {"P1_Line13_YesNo[0]": "/Y"}), (False, {"P1_Line13_YesNo[1]": "/N"})):
        answers = {"i131_refugee_status": answer}
        flags = {(flag["code"], flag["category"]) for flag in evaluate_form_answers("i131", answers)["flags"]}
        assert build_form_pdf_field_payload("i131", answers, _available("i-131")).checkbox_values == box
        assert (("i131_refugee_status", "outside_niche") in flags) is answer

    # Left unanswered, neither box is ticked, and case facts never propose an answer.
    assert "P1_Line13" not in str(build_form_pdf_field_payload("i131", {}).checkbox_values)
    proposals = build_form_answer_proposals_from_case_data("i131", {"wants_i131": True, "i485_family_category": "spouse_us_citizen"})
    assert "i131_refugee_status" not in {proposal["question_id"] for proposal in proposals}


@pytest.mark.parametrize(
    ("answers", "warning"),
    [
        ({"i131_physical_same_as_mailing": False}, "Physical country, if different (Part 2, Item 4)"),
        ({"i131_prior_advance_parole": True}, "Date issued for the last advance parole document (Part 4, Item 3.b)"),
        ({"i131_prior_reentry_refugee_document": True}, "(Part 4, Item 2.c)"),
        ({"beneficiary_last_name": "Rivera"}, "Height in feet (Part 3, Item 3)"),
        ({"beneficiary_last_name": "Rivera"}, "write N/A if the applicant has no Social Security number"),
        ({"beneficiary_last_name": "Rivera"}, "write D/S in the box"),
        ({"i131_replacement_request": True}, "Part 4, Items 5-6.b"),
        ({"interpreter_used": True}, "Part 10 must be completed"),
        ({"preparer_used": True}, "Part 11 must be completed"),
        ({"additional_information_needed": True}, "Write it in Part 12"),
    ],
)
def test_i131_boxes_left_blank_are_warned_about(answers: dict, warning: str, tmp_path: Path) -> None:
    assert warning in _i131_warnings(answers, tmp_path)


def test_i131_long_lists_of_names_use_more_of_part_12() -> None:
    names = [f"Ana Maria Number{index}" for index in range(10)]
    answers = {
        "beneficiary_other_names": "\n".join(names),
        "i131_other_names_birth_dates": "\n".join(["07/19/1990"] * len(names)),
    }
    payload = build_form_pdf_field_payload("i131", answers, _available("i-131"))
    boxes = [payload.text_values.get(f"Part12_Line{item}_AdditionalInfo[0]", "") for item in (3, 4, 5)]

    # Each box prints three lines, and a fourth would be cut off.
    assert all(len(box.splitlines()) <= 3 for box in boxes)
    assert " ".join(boxes).replace("\n", " ").count("(date of birth 07/19/1990)") == len(names)
    assert payload.unmapped_answered_questions == []


def test_i131_ticks_every_race_listed_on_the_i485() -> None:
    payload = build_form_pdf_field_payload(
        "i131", {"beneficiary_race_primary": "white", "beneficiary_race": ["white", "asian"]}, _available("i-131")
    )

    assert payload.checkbox_values == {"P3_Line2_Race_White[0]": "/W", "P3_Line2_Race_Asian[0]": "/A"}
    assert payload.unmapped_answered_questions == []


def test_i131_long_travel_answers_wrap_and_warn_when_they_do_not_fit(tmp_path: Path) -> None:
    purpose = "Visit my parents and attend my sister's wedding, then return to my home and spouse in the United States. "
    fits = build_form_pdf_field_payload("i131", {"i131_travel_purpose": purpose * 3}, _available("i-131"))
    lines = fits.text_values["P7_Line2_Purpose[0]"].splitlines()

    assert len(lines) > 1 and max(len(line) for line in lines) <= 85
    assert "P7_Line2_Purpose" not in _i131_warnings({"i131_travel_purpose": purpose * 3}, tmp_path)
    assert "P7_Line2_Purpose[0]" in _i131_warnings({"i131_travel_purpose": purpose * 8}, tmp_path)


def test_other_names_that_do_not_fit_are_reported() -> None:
    names = "\n".join(f"Unsplittable Name Number {index}" for index in range(40))
    payload = build_form_pdf_field_payload("i131", {"beneficiary_other_names": names}, _available("i-131"))

    assert [entry["question_id"] for entry in payload.unmapped_answered_questions] == ["beneficiary_other_names"]


def test_structured_i485_other_names_propose_as_lines() -> None:
    proposals = build_form_answer_proposals_from_case_data(
        "i765", {"beneficiary_other_names": [{"family_name": "Rivera", "given_name": "Ana", "middle_name": "M"}]}
    )

    assert next(item for item in proposals if item["question_id"] == "beneficiary_other_names")["value"] == "Rivera, Ana M"


def test_i130a_free_text_employment_history_goes_to_part7() -> None:
    history = "Acme Corp, analyst, 2019 to 2021. Unemployed 2021 to 2022. " * 3
    payload = build_i130a_pdf_field_payload({"beneficiary_employment_history": history}, _available("i-130a"))

    assert payload.text_values["Pt7Line3a_PageNumber[0]"] == "2"
    assert payload.text_values["Pt7Line3b_PartNumber[0]"] == "2"
    assert "Acme Corp" in payload.text_values["Pt7Line3d_AdditionalInfo[0]"]
    assert max(len(line) for line in payload.text_values["Pt7Line3d_AdditionalInfo[0]"].splitlines()) <= 38
    assert payload.missing_template_fields == []
    assert {entry["field_key"] for entry in payload.mapped_fields} == {"beneficiary_employment_history"}


def test_i130a_structured_employment_fills_both_employers_then_part7() -> None:
    payload = build_i130a_pdf_field_payload(
        {
            "beneficiary_current_employer_or_school": "Acme",
            "beneficiary_employment_history": [
                {"name": "Acme", "occupation": "Analyst", "line1": "1 Main St", "line2": "Apt 2", "city": "Austin", "state": "Texas", "zip": "78701", "from": "2022-01-01"},
                {"name": "Beta", "occupation": "Clerk", "line1": "9 Elm", "line2": "Ste 4", "city": "Reno", "state": "NV", "from": "2019-01-01", "to": "2021-12-31"},
                {"name": "Gamma", "occupation": "Intern", "from": "2018-01-01", "to": "2018-12-31"},
            ],
        },
        _available("i-130a"),
    )

    assert payload.text_values["Pt2Line1_EmployerOrCompName[0]"] == "Acme"
    assert payload.text_values["Pt2Line2d_State[0]"] == "TX"
    assert payload.text_values["Pt2Line2b_AptSteFlrNumber[0]"] == "2"
    assert payload.checkbox_values["Pt2Line2b_Unit[0]"] == "/ APT "
    assert payload.text_values["Pt2Line5_EmployerOrCompName[0]"] == "Beta"
    assert payload.text_values["Pt2Line8b_DateTo[0]"] == "12/31/2021"
    assert payload.checkbox_values["Pt2Line6_Unit[1]"] == "/ STE "
    assert "Gamma" in payload.text_values["Pt7Line3d_AdditionalInfo[0]"]
    assert payload.missing_template_fields == []


def test_i130a_does_not_overwrite_the_current_employer_answer() -> None:
    payload = build_i130a_pdf_field_payload(
        {
            "beneficiary_current_employer_or_school": "Acme",
            "beneficiary_employment_history": [{"name": "Older Name", "line1": "1 Main St"}],
        },
        _available("i-130a"),
    )

    assert payload.text_values["Pt2Line1_EmployerOrCompName[0]"] == "Acme"
    assert "Pt2Line2a_StreetNumberName[0]" not in payload.text_values


def test_i130a_history_too_long_for_part7_is_reported() -> None:
    payload = build_form_pdf_field_payload("i130a", {"beneficiary_employment_history": "job detail " * 400}, _available("i-130a"))

    assert "beneficiary_employment_history" in {entry["question_id"] for entry in payload.unmapped_answered_questions}


def _sample(question: dict) -> list:
    answer_type = question["answer_type"]
    if answer_type == "boolean":
        return [True, False]
    if question.get("options"):
        values = [option["value"] for option in question["options"]]
        return [[value] for value in values] if answer_type == "multi_select" else values
    if answer_type == "date":
        return ["2020-01-02"]
    if answer_type == "number":
        return [2]
    if question.get("entry_fields"):
        entry = {field["key"]: "1" for field in question["entry_fields"]}
        return [entry if answer_type == "address" else [entry]]
    return ["1"]


FORM_QUESTIONS = {
    "i765": lambda: all_supplemental_form_questions("i765"),
    "i131": lambda: all_supplemental_form_questions("i131"),
    "i864": lambda: all_supplemental_form_questions("i864"),
    "i130": all_i130_questions,
    "i130a": all_i130a_questions,
}


@pytest.mark.parametrize("form_key", sorted(FORM_QUESTIONS))
def test_answers_reach_the_form_or_are_reported(form_key: str) -> None:
    template = {"i765": "i-765", "i131": "i-131", "i864": "i-864", "i130": "i-130", "i130a": "i-130a"}[form_key]
    available = _available(template)
    silent = []
    for question in FORM_QUESTIONS[form_key]():
        question_id = question["id"]
        if question_id in NON_PDF_CONTROL_QUESTIONS:
            continue
        for answer in _sample(question):
            payload = build_form_pdf_field_payload(form_key, {question_id: answer}, available)
            reported = {entry["question_id"] for entry in payload.unmapped_answered_questions}
            if not (set(payload.text_values) | set(payload.checkbox_values)) and question_id not in reported:
                silent.append((question_id, answer))
            assert not payload.missing_template_fields, question_id

    assert silent == []


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        ("B-2", "B2"),
        ("B-1 visitor for business", "B1"),
        ("parolee", "PAR"),
        ("H-1B", "H1B"),
        ("DT", "DT"),
    ],
)
def test_i130_class_of_admission_prints_an_option_of_the_dropdown(answer: str, code: str) -> None:
    payload = build_i130_pdf_field_payload({"beneficiary_class_of_admission": answer}, _available("i-130"))

    assert payload.text_values["Pt4Line21a_ClassOfAdmission[0]"] == code


@pytest.mark.parametrize("answer", ["TN", "L-2S", "E-1S", "E-2S", "E-3S", "Visa Waiver", "in parole"])
def test_i130_class_of_admission_stays_blank_and_warns_when_no_option_matches(answer: str, tmp_path) -> None:
    values = {"beneficiary_class_of_admission": answer}

    assert "Pt4Line21a_ClassOfAdmission[0]" not in build_i130_pdf_field_payload(values, _available("i-130")).text_values
    generated = generate_i130_pdf(case_id=uuid4(), values=values, output_dir=tmp_path)
    assert I130_CLASS_NOT_OFFERED_WARNING in generated.warnings


def test_i130_class_of_admission_codes_match_the_blank_form() -> None:
    field = PdfReader("blank-immigration-documents/i-130.pdf").get_fields()["form1[0].#subform[6].Pt4Line21a_ClassOfAdmission[0]"]
    options = {option[0] if isinstance(option, list) else option for option in field["/Opt"]}

    assert options - {""} == I130_CLASS_OF_ADMISSION_CODES


def test_i130a_prints_every_job_when_the_current_employer_is_not_first_in_the_history() -> None:
    payload = build_i130a_pdf_field_payload(
        {
            "beneficiary_current_employer_or_school": "New Co",
            "beneficiary_employment_history": [
                {"name": "Old Co", "line1": "1 Old St", "to": "2021-01-01"},
                {"name": "New Co", "line1": "9 New Ave", "from": "2021-01-02"},
            ],
        },
        _available("i-130a"),
    )

    assert payload.text_values["Pt2Line1_EmployerOrCompName[0]"] == "New Co"
    assert payload.text_values["Pt2Line2a_StreetNumberName[0]"] == "9 New Ave"
    assert payload.text_values["Pt2Line5_EmployerOrCompName[0]"] == "Old Co"
    assert payload.text_values["Pt2Line6_StreetNumberName[0]"] == "1 Old St"


def test_i130a_keeps_a_past_job_address_off_the_current_employer() -> None:
    values = enrich_case_fact_aliases(
        {
            "beneficiary_current_employer_or_school": "Laney College",
            "beneficiary_employment_history": [{"name": "Old Co", "line1": "1 Old St"}],
        }
    )

    assert "beneficiary_current_employer_address_line1" not in values


def test_only_open_history_entry_supplies_a_missing_current_employer() -> None:
    values = enrich_case_fact_aliases(
        {
            "beneficiary_employment_history": [
                {"name": "Old Co", "line1": "1 Old St", "to": "2021-01-01"},
                {"name": "New Co", "line1": "9 New Ave", "from": "2021-01-02"},
            ],
        }
    )
    payload = build_i130a_pdf_field_payload(values, _available("i-130a"))

    assert payload.text_values["Pt2Line1_EmployerOrCompName[0]"] == "New Co"
    assert payload.text_values["Pt2Line2a_StreetNumberName[0]"] == "9 New Ave"
    assert payload.text_values["Pt2Line4a_DateFrom[0]"] == "01/02/2021"
    assert payload.text_values["Pt2Line5_EmployerOrCompName[0]"] == "Old Co"


def test_two_open_history_entries_do_not_guess_the_current_employer() -> None:
    values = enrich_case_fact_aliases(
        {"beneficiary_employment_history": [{"name": "A Co", "line1": "1 A St"}, {"name": "B Co", "line1": "2 B St"}]}
    )

    assert "beneficiary_current_employer_or_school" not in values
    assert "beneficiary_current_employer_address_line1" not in values


def test_i130a_checks_one_unit_box_when_the_answer_and_history_differ() -> None:
    payload = build_i130a_pdf_field_payload(
        {
            "beneficiary_current_employer_or_school": "Acme",
            "beneficiary_current_employer_address_line2": "Apt 4",
            "beneficiary_employment_history": [{"name": "Acme", "line1": "1 A St", "line2": "Ste 200"}],
        },
        _available("i-130a"),
    )

    assert payload.text_values["Pt2Line2b_AptSteFlrNumber[0]"] == "4"
    assert "Pt2Line2b_Unit[0]" in payload.checkbox_values
    assert "Pt2Line2b_Unit[1]" not in payload.checkbox_values


def test_i130a_note_only_employment_continues_in_part7() -> None:
    payload = build_i130a_pdf_field_payload(
        {"beneficiary_employment_history": [{"notes": "Legacy job text"}, {"name": "Acme"}]}, _available("i-130a")
    )

    assert payload.text_values["Pt2Line1_EmployerOrCompName[0]"] == "Acme"
    assert "Legacy job text" in payload.text_values["Pt7Line3d_AdditionalInfo[0]"]


def test_i130a_foreign_address_question_offers_structured_fields_the_pdf_reads() -> None:
    question = next(item for item in all_i130a_questions() if item["id"] == "beneficiary_recent_foreign_address")
    keys = {field["key"] for field in question["entry_fields"]}

    assert question["answer_type"] == "address"
    assert set(I130A_FOREIGN_ADDRESS_FIELD_MAP) <= keys
    assert "line2" in keys


@pytest.mark.parametrize(
    ("value", "answered"),
    [
        (None, False),
        ("", False),
        ("   ", False),
        ([], False),
        ({}, False),
        (["", None], False),
        ({"line1": "", "city": "  "}, False),
        ([{"line1": ""}], False),
        (False, True),
        (0, True),
        ("Austin", True),
        ({"line1": "", "city": "Austin"}, True),
        ([{"line1": "1 Main St"}], True),
    ],
)
def test_value_is_answered_treats_blank_form_controls_as_no_answer(value: object, answered: bool) -> None:
    assert value_is_answered(value) is answered


def test_a_cleared_address_does_not_block_its_proposal() -> None:
    # The address control saves blank keys when a user clears it, which must not read as an answer.
    assert not value_is_answered({"line1": "", "line2": "", "city": "", "country": ""})
    payload = build_i130a_pdf_field_payload(
        {"beneficiary_recent_foreign_address": {"line1": "", "city": ""}}, _available("i-130a")
    )
    assert "beneficiary_recent_foreign_address" not in {entry["field_key"] for entry in payload.mapped_fields}


def test_employment_continuation_line_prints_form_dates():
    line = employment_continuation_line({"name": "Acme", "from": "2025-04-01", "to": "2026-01-15"})

    assert "04/01/2025 - 01/15/2026" in line


def test_i131_leaves_overseas_location_blank_for_a_us_delivery_address():
    answers = {"i131_processing_city": "Bogota", "i131_processing_country": "Colombia"}

    domestic = build_form_pdf_field_payload(
        "i131", {**answers, "i131_processing_location": "domestic_address"}, _available("i-131")
    )
    overseas = build_form_pdf_field_payload(
        "i131", {**answers, "i131_processing_location": "overseas_office"}, _available("i-131")
    )

    assert domestic.checkbox_values == {"P4_Line7a[0]": "/A"}
    assert overseas.checkbox_values == {"P4_Line7a[1]": "/B"}
    assert "Colombia" not in domestic.text_values.values()
    assert "Colombia" in overseas.text_values.values()
    assert "Bogota" in overseas.text_values.values()


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda scenario: scenario.slug)
def test_seeded_employer_country_does_not_assume_colombia(scenario):
    config = get_supplemental_form_config("i130a")
    questions = {question["id"]: question for page in config["pages"] for question in page["questions"]}

    answer = _answer_for_question("i130a", questions["beneficiary_current_employer_country"], _scenario_answers(scenario))

    assert answer == "United States"


@pytest.mark.parametrize("form_key", ["i130", "i130a", "i765", "i131", "i864"])
def test_happy_path_seed_does_not_print_placeholder_text(form_key):
    sample = sample_answers()
    config = get_supplemental_form_config(form_key)

    answers = {
        question["id"]: _answer_for_question(form_key, question, sample)
        for page in config["pages"]
        for question in page["questions"]
    }

    assert "Sample response" not in answers.values()


def test_i130_prints_petitioner_biographics_and_prior_petition_answer():
    payload = build_i130_pdf_field_payload(
        {
            "petitioner_ethnicity": "hispanic_or_latino",
            "petitioner_race": ["white", "asian"],
            "petitioner_height_feet": 5,
            "petitioner_height_inches": 0,
            "petitioner_weight_pounds": 95,
            "petitioner_eye_color": "hazel",
            "petitioner_hair_color": "white",
            "petitioner_filed_prior_petition": True,
        },
        _available("i-130"),
    )

    assert payload.missing_template_fields == []
    assert payload.checkbox_values == {
        "Pt3Line1_Ethnicity[1]": "/H",
        "Pt3Line2_Race_White[0]": "/W",
        "Pt3Line2_Race_Asian[0]": "/A",
        "Pt3Line5_EyeColor[2]": "/HZL",
        "Pt3Line6_HairColor[7]": "/WHT",
        "Part4Line1_Yes[0]": "/Y",
    }
    assert payload.text_values["Pt3Line3_HeightFeet[0]"] == "5"
    assert payload.text_values["Pt3Line3_HeightInches[0]"] == "0"
    assert [payload.text_values[f"Pt3Line4_Pound{digit}[0]"] for digit in (1, 2, 3)] == ["0", "9", "5"]


def test_every_i130_eye_and_hair_answer_has_a_checkbox():
    questions = {question["id"]: question for question in all_i130_questions()}

    for question_id in ("petitioner_eye_color", "petitioner_hair_color"):
        options = {option["value"] for option in questions[question_id]["options"]}
        assert options <= set(I130_CHECKBOX_FIELD_MAP[question_id])


def test_i130a_part_3_prints_the_foreign_employer():
    payload = build_i130a_pdf_field_payload(
        {
            "beneficiary_foreign_employer_or_school": [
                {"name": "Universidad", "city": "Bogota", "country": "Colombia", "occupation": "Student", "from": "2018-02-01"}
            ]
        },
        _available("i-130a"),
    )

    assert payload.missing_template_fields == []
    assert payload.text_values["Pt3Line1_EmployerOrCompName[0]"] == "Universidad"
    assert payload.text_values["Pt3Line2h_Country[0]"] == "Colombia"
    assert payload.text_values["Pt3Line4a_DateFrom[0]"] == "02/01/2018"


def test_i130a_part_3_prints_the_unit_and_continues_a_second_foreign_employer() -> None:
    payload = build_i130a_pdf_field_payload(
        {
            "beneficiary_foreign_employer_or_school": [
                {"name": "Grupo", "line2": "Flr 7", "state": "Antioquia", "zip": "050021", "country": "Colombia"},
                {"name": "Universidad"},
            ]
        },
        _available("i-130a"),
    )

    assert payload.missing_template_fields == []
    assert payload.text_values["Pt3Line2b_AptSteFlrNumber[0]"] == "7"
    assert payload.checkbox_values == {"Pt3Line2b_Unit[2]": "/ FLR "}
    assert payload.text_values["Pt3Line2f_Province[0]"] == "Antioquia"
    assert payload.text_values["Pt3Line2g_PostalCode[0]"] == "050021"
    assert payload.text_values["Pt7Line3d_AdditionalInfo[0]"] == "Universidad"


def _part7(payload) -> str:
    return " ".join(" ".join(payload.text_values.get(f"Pt7Line{line}d_AdditionalInfo[0]", "") for line in range(3, 8)).split())


def test_i130a_continues_earlier_addresses_in_part7_beside_the_jobs() -> None:
    payload = build_i130a_pdf_field_payload(
        {
            "beneficiary_prior_address_history": [
                {"line1": ""},
                {"line1": "1 Main St", "city": "Houston", "state": "Texas", "zip": "77006"},
                {"city": "Medellin", "country": "Colombia", "from": "2019-06-01", "to": "2025-02-17"},
                {"city": "Envigado", "country": "Colombia", "notes": "Family home"},
            ],
            "beneficiary_employment_history": [{"name": f"Job {index}"} for index in range(3)],
        },
        _available("i-130a"),
    )

    assert payload.missing_template_fields == []
    assert payload.text_values["Pt1Line6d_State[0]"] == "TX"
    assert [payload.text_values[f"Pt7Line3{part}[0]"] for part in ("a_PageNumber", "b_PartNumber", "c_ItemNumber")] == ["1", "1", "6"]
    part7 = _part7(payload)
    assert "Prior address 2: Medellin, Colombia; from 06/01/2019 to 02/17/2025" in part7
    assert "Prior address 3: Envigado, Colombia" in part7 and "Family home" in part7 and "Job 2" in part7


@pytest.mark.parametrize(
    "history", [[{"city": f"City number {index}"} for index in range(80)], "One long address after another. " * 200]
)
def test_i130a_addresses_too_long_for_part7_are_reported(history) -> None:
    payload = build_form_pdf_field_payload("i130a", {"beneficiary_prior_address_history": history}, _available("i-130a"))

    assert [entry["question_id"] for entry in payload.unmapped_answered_questions] == ["beneficiary_prior_address_history"]


def test_i130a_free_text_address_history_goes_to_part7() -> None:
    payload = build_form_pdf_field_payload(
        "i130a", {"beneficiary_prior_address_history": "12 Oak St, Austin, 2020 to 2022"}, _available("i-130a")
    )

    assert _part7(payload) == "12 Oak St, Austin, 2020 to 2022"
    assert payload.unmapped_answered_questions == []


def test_i130a_foreign_entries_use_the_province_and_postal_code_boxes() -> None:
    foreign = {"line1": "Carrera 25", "city": "Manizales", "state": "Caldas", "zip": "170004", "country": "Colombia"}
    payload = build_i130a_pdf_field_payload(
        {
            "beneficiary_prior_address_history": [foreign],
            "beneficiary_recent_foreign_address": foreign,
            "beneficiary_employment_history": [{"name": "Grupo", **foreign}],
        },
        _available("i-130a"),
    )

    provinces = ("Pt1Line6f_Province[0]", "Pt1Line8d_Province[0]", "Pt2Line2f_Province[0]")
    postal_codes = ("Pt1Line6g_PostalCode[0]", "Pt1Line8e_PostalCode[0]", "Pt2Line2g_PostalCode[0]")
    assert [payload.text_values[field] for field in provinces] == ["Caldas"] * 3
    assert [payload.text_values[field] for field in postal_codes] == ["170004"] * 3
    assert not {"Pt1Line6d_State[0]", "Pt1Line6e_ZipCode[0]", "Pt2Line2d_State[0]", "Pt2Line2e_ZipCode[0]"} & set(payload.text_values)


def test_i130a_part7_boxes_hold_no_more_lines_than_they_print() -> None:
    jobs = [{"name": f"Job {index}", "notes": "First line\nSecond line"} for index in range(12)]
    payload = build_i130a_pdf_field_payload({"beneficiary_employment_history": jobs}, _available("i-130a"))
    boxes = [value for field, value in payload.text_values.items() if "AdditionalInfo" in field]

    assert len(boxes) > 1 and max(len(box.splitlines()) for box in boxes) <= 14
    # A note on a job with its own row is continued too.
    assert all(f"Job {index} |" in _part7(payload) for index in range(12))


NUMBER_FIELDS = {
    "i485": ("beneficiary_ssn", "Pt1Line19_SSN[0]", "Pt1Line4_AlienNumber[0]", "Pt3Line3_DaytimePhoneNumber1[0]"),
    "i765": ("beneficiary_social_security_number", "Line12b_SSN[0]", "Line7_AlienNumber[0]", "Pt3Line3_DaytimePhoneNumber1[0]"),
    "i131": ("beneficiary_social_security_number", "Part2_Line10_SSN[0]", "Part2_Line5_AlienNumber[0]", "Part9_Line1_DayPhone[0]"),
    "i864": (
        "petitioner_social_security_number",
        "P4_Line10_SocialSecurityNumber[0]",
        "P2_Line5_AlienNumber[0]",
        "P2_Line7_DaytimePhoneNumber[0]",
    ),
    "i130": ("beneficiary_social_security_number", "Pt4Line3_SSN[0]", "Pt4Line1_AlienNumber[0]", "Pt4Line14_DaytimePhoneNumber[0]"),
    "i130a": (None, None, "Pt1Line1_AlienNumber[0]", "Pt4Line3_DaytimePhoneNumber1[0]"),
}


@pytest.mark.parametrize("form_key", NUMBER_FIELDS)
def test_numbers_print_as_the_same_digits_on_every_form_and_are_never_cut(form_key: str) -> None:
    ssn_question, *fields = NUMBER_FIELDS[form_key]
    build = build_i485_pdf_field_payload if form_key == "i485" else partial(build_form_pdf_field_payload, form_key)
    questions = (ssn_question, "beneficiary_a_number", "beneficiary_phone")

    def answers(*values: str) -> dict:
        return {question: value for question, value in zip(questions, values, strict=True) if question}

    good = build(answers("123-45-6789", "A-245-678-913", "+1 (415) 555-0100"))
    bad = build(answers("123-45-67890", "A-245-678-9130", "415 555 0100 ext 123456"))

    assert [good.text_values.get(field) for field in fields] == [fields[0] and "123456789", "245678913", "4155550100"]
    assert good.unmapped_answered_questions == []
    assert not set(fields) & set(bad.text_values)
    assert {entry["question_id"] for entry in bad.unmapped_answered_questions} == {question for question in questions if question}


@pytest.mark.parametrize(
    ("weight", "printed"),
    [(150.5, "151"), ("150.4", "150"), ("98", "098"), (1500, ""), (999.5, ""), (0, ""), ("150 lbs", ""), ("nan", "")],
)
@pytest.mark.parametrize(
    ("form_key", "question", "prefix"),
    [
        ("i485", "beneficiary_weight_pounds", "Pt7Line4_Weight"),
        ("i131", "beneficiary_weight_pounds", "P3_Line4_Pound"),
        ("i130", "petitioner_weight_pounds", "Pt3Line4_Pound"),
    ],
)
def test_weight_rounds_to_a_whole_pound_or_is_reported(form_key: str, question: str, prefix: str, weight: object, printed: str) -> None:
    build = build_i485_pdf_field_payload if form_key == "i485" else partial(build_form_pdf_field_payload, form_key)
    payload = build({question: weight})

    assert "".join(payload.text_values.get(f"{prefix}{digit}[0]", "") for digit in (1, 2, 3)) == printed
    assert [entry["question_id"] for entry in payload.unmapped_answered_questions] == ([] if printed else [question])


@pytest.mark.parametrize(
    ("status", "reported"), [("separated", ["beneficiary_current_marital_status"]), ("married", [])]
)
def test_i765_reports_a_marital_status_with_no_box(status: str, reported: list[str]) -> None:
    payload = build_form_pdf_field_payload("i765", {"beneficiary_current_marital_status": status}, _available("i-765"))

    assert [entry["question_id"] for entry in payload.unmapped_answered_questions] == reported


def test_i864_unticked_family_members_answer_is_not_reported() -> None:
    assert build_form_pdf_field_payload("i864", {"i864_sponsoring_family_members": False}).unmapped_answered_questions == []


@pytest.mark.parametrize("answer", [True, False])
def test_i765_item_30_stays_blank_for_a_c9_applicant(answer: bool) -> None:
    payload = build_form_pdf_field_payload(
        "i765", {"i765_eligibility_category": "c9_pending_i485", "i765_arrested_or_convicted": answer}, _available("i-765")
    )

    assert payload.checkbox_values == {}
    assert payload.unmapped_answered_questions == []


def test_g1145_prefers_the_mobile_number_and_warns_when_none_fits(tmp_path: Path) -> None:
    phones = {"beneficiary_mobile_phone": "713-555-0187", "beneficiary_phone": "713-555-0100"}
    too_long = generate_g1145_pdf(case_id=uuid4(), values={"beneficiary_phone": "1234567890123456"}, output_path=tmp_path / "g.pdf")

    assert build_g1145_pdf_field_payload(phones).text_values["MobilePhoneNumber[0]"] == "7135550187"
    assert G1145_PHONE_LEFT_BLANK_WARNING in too_long.warnings


@pytest.mark.parametrize(
    ("unit", "box", "number"),
    [
        ("Flr 3", "flr", "3"),
        ("3rd Floor", "flr", "3rd"),
        ("12th Fl.", "flr", "12th"),
        ("Ste 200", "ste", "200"),
        ("Apt 4B", "apt", "4B"),
        ("Casa 9", "apt", "Casa 9"),
    ],
)
def test_unit_word_picks_its_box_before_or_after_the_number(unit: str, box: str, number: str) -> None:
    text_values: dict[str, str] = {}
    checkbox_values: dict[str, str] = {}
    add_unit_fields(
        text_values=text_values,
        checkbox_values=checkbox_values,
        value=unit,
        apt_field="apt",
        ste_field="ste",
        flr_field="flr",
        number_field="number",
    )

    assert text_values == {"number": number}
    assert set(checkbox_values) == {box}
