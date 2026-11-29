"""Validated AI question outputs and the supported interview distributions."""

from collections import Counter
from difflib import SequenceMatcher
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator


QUESTION_CATEGORIES = ("Project", "Technical", "Scenario", "Deep Dive", "Role-Specific")
QuestionCategory = Literal["Project", "Technical", "Scenario", "Deep Dive", "Role-Specific"]
QuestionDifficulty = Literal["easy", "medium", "hard"]
GroundingSource = Literal["resume", "job_role", "job_description"]
GroundingType = Literal["resume_experience", "general_technical", "job_fit"]
SUPPORTED_COUNTS = (5, 7, 10)


def category_distribution(count: int, *, job_targeted: bool = True) -> dict[str, int]:
    """Return the balanced allocation, reserving Role-Specific for targeted interviews."""
    if count == 5:
        distribution = dict.fromkeys(QUESTION_CATEGORIES, 1)
    elif count == 7:
        distribution = {"Project": 2, "Technical": 2, "Scenario": 1, "Deep Dive": 1, "Role-Specific": 1}
    elif count == 10:
        distribution = dict.fromkeys(QUESTION_CATEGORIES, 2)
    else:
        raise ValueError("Question count must be 5, 7, or 10.")
    if not job_targeted:
        distribution["Technical"] += distribution["Role-Specific"]
        distribution["Role-Specific"] = 0
    return distribution


def questions_are_near_duplicate(left: str, right: str) -> bool:
    """Catch repeated questions despite minor wording changes."""
    normalize = lambda value: " ".join(value.casefold().split())
    left_text, right_text = normalize(left), normalize(right)
    if left_text == right_text:
        return True
    left_words, right_words = set(left_text.split()), set(right_text.split())
    overlap = len(left_words & right_words) / max(1, len(left_words | right_words))
    return overlap >= 0.82 or SequenceMatcher(None, left_text, right_text).ratio() >= 0.9


class SupportingFact(BaseModel):
    """Exact source citation supporting a question's factual grounding."""

    model_config = ConfigDict(extra="forbid")

    source: GroundingSource
    section: str = Field(min_length=1, max_length=32)
    fact: str = Field(min_length=1, max_length=1500)


class GeneratedQuestion(BaseModel):
    """One candidate-grounded question before it receives a database ID."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=12, max_length=500)
    category: QuestionCategory
    difficulty: QuestionDifficulty
    skill_tags: list[str] = Field(min_length=1, max_length=5)
    supporting_facts: list[SupportingFact] = Field(min_length=1, max_length=4)
    grounding_type: GroundingType

    @model_validator(mode="after")
    def validate_tags(self) -> "GeneratedQuestion":
        if any(not tag.strip() for tag in self.skill_tags):
            raise ValueError("Question skill tags must be nonempty")
        if len({tag.casefold().strip() for tag in self.skill_tags}) != len(self.skill_tags):
            raise ValueError("Question skill tags must be distinct")
        return self


class GeneratedQuestions(BaseModel):
    """A complete 5, 7, or 10 question set with the required distribution."""

    model_config = ConfigDict(extra="forbid")

    questions: list[GeneratedQuestion] = Field(min_length=5, max_length=10)

    @model_validator(mode="after")
    def validate_question_set(self) -> "GeneratedQuestions":
        if len(self.questions) not in SUPPORTED_COUNTS:
            raise ValueError("Question count must be 5, 7, or 10")
        actual = Counter(question.category for question in self.questions)
        actual_distribution = {category: actual.get(category, 0) for category in QUESTION_CATEGORIES}
        valid_distributions = {
            tuple(sorted(category_distribution(len(self.questions), job_targeted=targeted).items()))
            for targeted in (False, True)
        }
        if tuple(sorted(actual_distribution.items())) not in valid_distributions:
            raise ValueError("Question categories do not match the selected interview distribution")
        for index, question in enumerate(self.questions):
            if any(questions_are_near_duplicate(question.question, other.question) for other in self.questions[index + 1:]):
                raise ValueError("Questions must be distinct")
        return self

    def validate_requested_count(self, count: int) -> "GeneratedQuestions":
        if len(self.questions) != count:
            raise ValueError("AI provider returned a different number of questions than requested")
        return self


class AnswerEvaluation(BaseModel):
    """Validated semantic assessment; the aggregate is computed by the backend."""

    model_config = ConfigDict(extra="forbid")

    technical_correctness: int = Field(ge=0, le=10)
    conceptual_understanding: int = Field(ge=0, le=10)
    relevance: int = Field(ge=0, le=10)
    completeness: int = Field(ge=0, le=10)
    practical_application: int = Field(ge=0, le=10)
    communication_clarity: int = Field(ge=0, le=10)
    strengths: list[str] = Field(max_length=6)
    missing_concepts: list[str] = Field(max_length=8)
    technical_inaccuracies: list[str] = Field(max_length=6)
    improvement_suggestions: list[str] = Field(min_length=1, max_length=6)
    stronger_answer_example: str = Field(min_length=1, max_length=2500)
    summary: str = Field(min_length=1, max_length=700)
    follow_up_recommended: bool
    follow_up_question: str | None = Field(default=None, max_length=700)

    @model_validator(mode="after")
    def follow_up_fields_agree(self) -> "AnswerEvaluation":
        has_question = bool(self.follow_up_question and self.follow_up_question.strip())
        if self.follow_up_recommended != has_question:
            raise ValueError("Follow-up recommendation and question must agree")
        return self

    @computed_field
    @property
    def overall_score(self) -> float:
        weighted = (
            self.technical_correctness * 0.25
            + self.conceptual_understanding * 0.20
            + self.relevance * 0.15
            + self.completeness * 0.15
            + self.practical_application * 0.15
            + self.communication_clarity * 0.10
        )
        return round(weighted, 1)
