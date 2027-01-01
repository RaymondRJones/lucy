"""Sample I-485 answers for seeds and tests."""

from __future__ import annotations

from typing import Any

from app.content.i485_questionnaire import all_i485_questions

SAMPLE_I485_ANSWERS: dict[str, Any] = {
    "beneficiary_a_number": "",
    "beneficiary_last_name": "Sample",
    "beneficiary_first_name": "Avery",
    "beneficiary_middle_name": "Maria",
    "beneficiary_date_of_birth": "1998-06-14",
    "beneficiary_used_other_dob": False,
    "beneficiary_has_a_number": False,
    "beneficiary_has_other_a_numbers": False,
    "beneficiary_sex": "female",
    "beneficiary_city_of_birth": "Bogota",
    "beneficiary_country_of_birth": "Colombia",
    "beneficiary_country_of_citizenship": "Colombia",
    "beneficiary_uscis_online_account_number": "",
    "beneficiary_passport_number": "X1234567",
    "beneficiary_passport_expiration": "2030-08-01",
    "beneficiary_passport_country": "Colombia",
    "beneficiary_visa_number": "VISA123456",
    "beneficiary_visa_issued_on": "2024-02-01",
    "beneficiary_last_arrival_city": "Miami",
    "beneficiary_last_arrival_state": "FL",
    "beneficiary_last_arrival_date": "2025-04-10",
    "beneficiary_last_arrival_type": "admitted",
    "beneficiary_class_of_admission": "B-2",
    "beneficiary_i94_number": "123456789A1",
    "beneficiary_last_arrival_first_us_presence": False,
    "beneficiary_status_expires_on": "2026-10-09",
    "beneficiary_current_immigration_status": "B-2 visitor",
    "beneficiary_current_status_expires_on": "2026-10-09",
    "beneficiary_alien_crewman_visa": False,
    "beneficiary_joined_vessel_or_aircraft": False,
    "beneficiary_current_address_line1": "123 Sample Street",
    "beneficiary_current_address_line2": "Apt 4B",
    "beneficiary_current_city": "Oakland",
    "beneficiary_current_state": "CA",
    "beneficiary_current_zip": "94612",
    "beneficiary_address_since": "2025-04-15",
    "beneficiary_current_address_five_years": False,
    "beneficiary_prior_address_history": [
        {
            "line1": "456 Prior Avenue",
            "line2": "Apt 2",
            "city": "Sunnyvale",
            "state": "CA",
            "zip": "94086",
            "country": "United States",
            "from": "2023-01-01",
            "to": "2025-04-14",
        }
    ],
    "beneficiary_recent_foreign_address": {
        "line1": "789 Calle Falsa",
        "city": "Bogota",
        "country": "Colombia",
        "from": "2020-01-01",
        "to": "2022-12-31",
    },
    "beneficiary_has_ssn": False,
    "beneficiary_wants_ssn": True,
    "beneficiary_ssn_disclosure_consent": True,
    "i485_in_removal_proceedings": False,
    "i485_underlying_petition_receipt": "",
    "i485_priority_date": "",
    "i485_applicant_role": "principal",
    "i485_family_category": "spouse_us_citizen",
    "i485_employment_based_category": False,
    "i485_special_category": False,
    "i485_245i": False,
    "i485_cspa": False,
    "i485_i864_exemption": "not_requesting_exemption",
    "prior_immigrant_visa_application": False,
    "prior_permanent_residence_application": False,
    "prior_lpr_status_rescinded": False,
    "beneficiary_current_employer_or_school": "Sample Community College",
    "beneficiary_current_occupation": "Student",
    "beneficiary_employment_history": [
        {
            "activity_type": "school",
            "name": "Sample Community College",
            "occupation": "Student",
            "line1": "100 College Way",
            "city": "Sunnyvale",
            "state": "CA",
            "zip": "94086",
            "country": "United States",
            "from": "2025-04-01",
            "to": "",
        }
    ],
    "beneficiary_foreign_employer_or_school": [
        {
            "name": "Universidad de Ejemplo",
            "occupation": "Student",
            "line1": "12 Avenida Central",
            "city": "Bogota",
            "country": "Colombia",
            "from": "2018-02-01",
            "to": "2022-12-15",
        }
    ],
    "parent1_last_name": "Sample",
    "parent1_first_name": "Rosa",
    "parent1_middle_name": "Elena",
    "parent1_name_at_birth": "Sample, Rosa Elena",
    "parent1_date_of_birth": "1972-03-03",
    "parent1_country_of_birth": "Colombia",
    "parent2_last_name": "Sample",
    "parent2_first_name": "Carlos",
    "parent2_middle_name": "Luis",
    "parent2_name_at_birth": "Sample, Carlos Luis",
    "parent2_date_of_birth": "1970-11-20",
    "parent2_country_of_birth": "Colombia",
    "beneficiary_current_marital_status": "married",
    "spouse_us_military": False,
    "beneficiary_marriage_count": 1,
    "petitioner_last_name": "Petitioner",
    "petitioner_first_name": "Jordan",
    "petitioner_middle_name": "Lee",
    "petitioner_citizenship_status": "us_citizen",
    "petitioner_date_of_birth": "1996-09-04",
    "petitioner_country_of_birth": "United States",
    "petitioner_current_address": {
        "line1": "123 Sample Street",
        "line2": "Apt 4B",
        "city": "Oakland",
        "state": "CA",
        "zip": "94612",
        "country": "United States",
    },
    "marriage_place_city": "Miami",
    "marriage_place_state": "FL",
    "marriage_place_country": "United States",
    "marriage_date": "2024-05-15",
    "current_spouse_applying_with_beneficiary": False,
    "beneficiary_prior_marriages": "",
    "children_count": 0,
    "beneficiary_ethnicity": "hispanic_or_latino",
    "beneficiary_race": ["white"],
    "beneficiary_height_feet": 5,
    "beneficiary_height_inches": 6,
    "beneficiary_weight_pounds": 135,
    "beneficiary_eye_color": "brown",
    "beneficiary_hair_color": "brown",
    "organizations_membership": False,
    "visa_denied": False,
    "admission_denied": False,
    "worked_without_authorization": False,
    "violated_nonimmigrant_status": False,
    "removal_proceedings_history": False,
    "final_removal_order": False,
    "reinstated_removal_order": False,
    "voluntary_departure_failed": False,
    "relief_from_removal": False,
    "j_exchange_two_year_rule": False,
    "ever_arrested_cited_charged_detained": False,
    "ever_committed_crime": False,
    "ever_pled_or_convicted": False,
    "ever_punished_by_judge": False,
    "controlled_substance_violation": False,
    "money_laundering": False,
    "criminal_explanations": "",
    "endanger_us_security": False,
    "family_security_activity": False,
    "weapons_sales_or_transport": False,
    "detention_or_prison_service": False,
    "communist_totalitarian_party": False,
    "public_charge_exempt_category": "not_exempt_complete_questions",
    "household_size": 2,
    "annual_household_income_band": "85001_141000",
    "household_assets_band": "18401_136000",
    "household_liabilities_band": "1_10100",
    "highest_education": "bachelor",
    "certifications_licenses_skills": "Bachelor's degree\nEnglish and Spanish fluency",
    "received_means_tested_public_benefit": False,
    "failed_to_attend_removal": False,
    "fraudulent_documents": False,
    "lied_for_immigration_benefit": False,
    "false_us_citizen_claim": False,
    "stowaway": False,
    "document_fraud_civil_penalty": False,
    "alien_smuggling": False,
    "entered_without_inspection": False,
    "deported_removed_or_departed_after_order": False,
    "unlawful_presence_after_1997": False,
    "beneficiary_phone": "0000000100",
    "beneficiary_email": "avery.sample@example.com",
    "applicant_reviewed_certification": True,
    "interpreter_used": False,
    "preparer_used": False,
    "additional_information_needed": False,
}


def build_sample_i485_answers() -> dict[str, Any]:
    answers = dict(SAMPLE_I485_ANSWERS)
    for question in all_i485_questions():
        if question["id"] in answers:
            continue
        if question.get("ideal_answer") is not None:
            answers[question["id"]] = question["ideal_answer"]
        elif question["answer_type"] == "boolean":
            answers[question["id"]] = False
        elif question["answer_type"] == "number":
            answers[question["id"]] = 1
        elif question["answer_type"] == "date":
            answers[question["id"]] = "2000-01-01"
        elif question["answer_type"] == "multi_select":
            answers[question["id"]] = [question["options"][0]["value"]] if question.get("options") else []
        elif question["answer_type"] == "select":
            answers[question["id"]] = question["options"][0]["value"] if question.get("options") else ""
        elif question["required"]:
            answers[question["id"]] = "Sample response"
        else:
            answers[question["id"]] = ""
    return answers
