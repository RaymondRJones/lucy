from __future__ import annotations

from app.content.uscis_requirements import USCIS_REQUIREMENTS
from app.services.rules.case_facts import CaseFactsContext, CaseFactsRuleEngine
from app.services.rules.checklist import ChecklistRuleContext, ChecklistRuleEngine
from app.services.rules.questionnaire import QuestionnaireEvaluationConfig, QuestionnaireRuleEngine


def test_case_facts_rule_engine_derives_workflow_and_escalation_facts():
    facts = CaseFactsRuleEngine().evaluate(
        CaseFactsContext(
            merged={
                "petitioner_citizenship_status": "us_citizen",
                "beneficiary_location": "usa",
                "beneficiary_entered_us_legally": False,
                "i130_filing_status": "pending",
                "beneficiary_country_of_birth": "Colombia",
                "wants_i765": True,
                "wants_i131": False,
                "first_marriage_for_both": True,
                "marriage_date": "2025-07-20",
                "household_size": 2,
            },
            normalize_country=lambda value: "CO" if str(value).lower() == "colombia" else None,
        )
    )

    assert facts["petitioner_is_us_citizen"] is True
    assert facts["concurrent_filing_eligible"] is False
    assert facts["i130_already_filed"] is True
    assert facts["country_is_colombia"] is True
    assert facts["complex_case"] is True
    assert facts["escalation_flags"]["unlawful_entry"] is True


def test_an_unanswered_entry_is_not_an_unlawful_entry():
    facts = CaseFactsRuleEngine().evaluate(CaseFactsContext(merged={"beneficiary_location": "usa"}, normalize_country=lambda value: None))

    assert facts["escalation_flags"]["unlawful_entry"] is False
    assert facts["concurrent_filing_eligible"] is False


def test_an_item_that_starts_to_apply_drops_its_not_applicable_status():
    def status(facts: dict, existing: str, uploads: int) -> str:
        decisions = ChecklistRuleEngine().evaluate(
            ChecklistRuleContext(
                facts=facts,
                upload_counts={"prior_marriage_termination_records": uploads},
                existing_status_by_code={"prior_marriage_termination_records": existing},
            )
        )
        return next(item for item in decisions if item.template.code == "prior_marriage_termination_records").completion_status

    assert status({"first_marriage_for_both": True}, "not_started", 0) == "not_applicable"
    assert status({"first_marriage_for_both": False}, "not_applicable", 0) == "not_started"
    assert status({"first_marriage_for_both": False}, "not_applicable", 1) == "uploaded"


def test_every_required_i130_item_is_listed_on_the_i130_tab():
    listed = {code for requirement in USCIS_REQUIREMENTS for code in requirement["related_checklist_codes"]}
    facts = {"petitioner_is_us_citizen": True, "concurrent_filing_eligible": True}
    decisions = ChecklistRuleEngine().evaluate(ChecklistRuleContext(facts=facts, upload_counts={}, existing_status_by_code={}))

    required = {item.template.code for item in decisions if item.applicability == "required"}
    # The checklist page shows the two review items on their own.
    assert required - listed == {"review_current_fees", "review_form_editions"}


def test_questionnaire_rule_engine_combines_required_mapped_flag_and_page_summary_rules():
    questions = [
        {
            "id": "name",
            "label": "Name",
            "required": True,
            "db_path": "intake.name",
            "pdf_ref": "Part 1",
        },
        {
            "id": "conditional_detail",
            "label": "Conditional detail",
            "required": False,
            "pdf_ref": "Part 2",
        },
        {
            "id": "risk_answer",
            "label": "Risk answer",
            "required": False,
            "risk_when": True,
            "risk_code": "blocking_risk",
            "pdf_ref": "Part 3",
        },
    ]
    config = QuestionnaireEvaluationConfig(
        form_key="test",
        ready_readiness="ready_for_standard_test_review",
        questions=questions,
        pages=[{"id": "page_1", "title": "Page 1", "questions": questions}],
        blocking_risk_codes={"blocking_risk"},
        outside_niche_risk_codes=set(),
        value_is_answered=lambda value: value not in (None, "", [], {}),
        risk_matches=lambda value, risk_when: risk_when is not None and value == risk_when,
        risk_title=lambda question: "Needs review",
        risk_description=lambda question: f"{question['label']} needs review.",
        conditional_required_ids=lambda answers: {"conditional_detail"} if answers.get("risk_answer") else set(),
    )

    evaluation = QuestionnaireRuleEngine().evaluate(
        {"name": "Avery", "risk_answer": True},
        config,
    )

    assert evaluation["required_questions"] == 2
    assert evaluation["answered_required"] == 1
    assert evaluation["completion_pct"] == 50
    assert evaluation["readiness"] == "needs_professional_review"
    assert evaluation["mapped_fields"] == [
        {"question_id": "name", "db_path": "intake.name", "pdf_ref": "Part 1"}
    ]
    assert evaluation["flags"][0]["code"] == "blocking_risk"
    assert evaluation["page_summaries"][0]["required_questions"] == 2
    assert evaluation["page_summaries"][0]["answered_required"] == 1
