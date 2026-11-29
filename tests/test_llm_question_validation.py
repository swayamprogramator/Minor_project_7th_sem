"""LLM response validation tests that do not require model binaries or llama.cpp."""

import sys
from pathlib import Path

import pytest

LLM_APP = Path(__file__).resolve().parents[1] / "llm-service" / "app"
sys.path.insert(0, str(LLM_APP))
from question_validation import QuestionValidationError, extract_json, validate_questions  # noqa: E402


PROFILE = {
    "skills": ["Python", "FastAPI"],
    "projects": ["Ledger API"],
    "experience": [],
    "education": ["Computer Science"],
    "domains": ["backend"],
}
QUESTION_TEXT = [
    "How did Python support request handling in the Ledger API?",
    "Which Python fundamentals mattered while developing the Ledger API?",
    "How would you diagnose a FastAPI failure in the Ledger API?",
    "What Ledger API design tradeoff would you investigate deeply?",
    "How do your FastAPI skills fit a backend engineering role?",
    "Which Python choice affected service boundaries in the Ledger API?",
    "What FastAPI capability supported Ledger API endpoints?",
    "How would you improve error handling in the Ledger API?",
    "Where could Python strengthen reliability in the Ledger API?",
    "What FastAPI design decision would you revisit for this role?",
]
CATEGORIES = {
    5: ["Project", "Technical", "Scenario", "Deep Dive", "Role-Specific"],
    7: ["Project", "Technical", "Scenario", "Deep Dive", "Role-Specific", "Project", "Technical"],
    10: ["Project", "Technical", "Scenario", "Deep Dive", "Role-Specific"] * 2,
}


def valid_questions(count=5, *, job_targeted=True):
    categories = list(CATEGORIES[count])
    if not job_targeted:
        categories = [category if category != "Role-Specific" else "Technical" for category in categories]
    return {"questions": [
        {"question": QUESTION_TEXT[index] if job_targeted or index < 4 else "Which FastAPI practice would you prioritize for a service?", "category": category}
        for index, category in enumerate(categories)
    ]}


VALID = valid_questions()


def test_valid_output_requires_categories_and_returns_grounded_concepts():
    questions = validate_questions(VALID, PROFILE, 5)
    assert [item["category"] for item in questions] == CATEGORIES[5]
    assert "Python" in questions[1]["expected_concepts"]
    assert questions[0]["skill_tags"]
    assert questions[0]["question"].endswith("?")


@pytest.mark.parametrize("count", [5, 7, 10])
def test_validates_supported_question_counts(count):
    assert len(validate_questions(valid_questions(count), PROFILE, count)) == count


def test_resume_only_distribution_omits_role_specific_category():
    payload = valid_questions(job_targeted=False)
    questions = validate_questions(payload, PROFILE, 5, job_targeted=False)
    assert [question["category"] for question in questions] == [
        "Project", "Technical", "Scenario", "Deep Dive", "Technical",
    ]

    payload["questions"][4]["category"] = "Role-Specific"
    with pytest.raises(QuestionValidationError, match="Role-Specific"):
        validate_questions(payload, PROFILE, 5, job_targeted=False)


def test_rejects_duplicate_or_ungrounded_questions():
    duplicate = valid_questions()
    duplicate["questions"][1] = {**duplicate["questions"][0], "category": "Technical"}
    with pytest.raises(QuestionValidationError, match="Duplicate"):
        validate_questions(duplicate, PROFILE, 5)

    ungrounded = valid_questions()
    ungrounded["questions"][0]["question"] = "How do you build a mobile application from scratch?"
    with pytest.raises(QuestionValidationError, match="grounded"):
        validate_questions(ungrounded, PROFILE, 5)


def test_extract_json_reports_safe_validation_error():
    with pytest.raises(QuestionValidationError, match="invalid JSON"):
        extract_json('{"candidate":private}')
