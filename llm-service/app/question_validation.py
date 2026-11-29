"""Pure validation helpers for locally generated interview questions."""

from __future__ import annotations

import json
import re
from collections import Counter
from difflib import SequenceMatcher
from typing import Any


class QuestionValidationError(ValueError):
    """Raised when model output does not meet the public question contract."""


def extract_json(text: str) -> dict[str, Any]:
    """Parse one JSON object from model text without returning its contents in errors."""
    cleaned = re.sub(r"^```(?:json)?\s*", "", text.strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        raise QuestionValidationError("Model response did not contain a JSON object")
    try:
        payload = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as error:
        raise QuestionValidationError("Model response contained invalid JSON") from error
    if not isinstance(payload, dict):
        raise QuestionValidationError("Model response must be a JSON object")
    return payload


def _profile_facts(profile: dict[str, list[str]]) -> list[str]:
    return [value.strip() for values in profile.values() for value in values if value.strip()]


def _relevant_facts(question: str, facts: list[str]) -> list[str]:
    question_words = set(re.findall(r"[a-z0-9+#.-]{3,}", question.casefold()))
    stop_words = {
        "the", "and", "for", "with", "from", "your", "you", "have", "has", "that",
        "this", "their", "them", "what", "when", "where", "which", "would", "could",
        "should", "about", "into", "using", "used", "built", "based", "describe",
        "explain", "experience", "project", "skills", "candidate", "technical",
    }
    relevant: list[str] = []
    for fact in facts:
        words = set(re.findall(r"[a-z0-9+#.-]{3,}", fact.casefold())) - stop_words
        if fact.casefold() in question.casefold() or words.intersection(question_words):
            concept = fact if fact.casefold() in question.casefold() else ", ".join(sorted(words.intersection(question_words)))
            if concept and concept not in relevant:
                relevant.append(concept)
    return relevant[:5]


def _near_duplicate(left: str, right: str) -> bool:
    left_text = " ".join(left.casefold().split())
    right_text = " ".join(right.casefold().split())
    left_words, right_words = set(left_text.split()), set(right_text.split())
    overlap = len(left_words & right_words) / max(1, len(left_words | right_words))
    return left_text == right_text or overlap >= 0.82 or SequenceMatcher(None, left_text, right_text).ratio() >= 0.9


def validate_questions(
    payload: object, profile: dict[str, list[str]], count: int, *, job_targeted: bool = True
) -> list[dict[str, Any]]:
    """Validate shape, category coverage, uniqueness and profile grounding."""
    if not isinstance(payload, dict) or not isinstance(payload.get("questions"), list):
        raise QuestionValidationError("Response must contain a questions array")
    items = payload["questions"]
    if len(items) != count:
        raise QuestionValidationError("Response question count did not match the request")

    allowed = {"Technical", "Project", "Scenario", "Deep Dive", "Role-Specific"}
    distribution = {
        5: {category: 1 for category in allowed},
        7: {"Project": 2, "Technical": 2, "Scenario": 1, "Deep Dive": 1, "Role-Specific": 1},
        10: {category: 2 for category in allowed},
    }.get(count)
    if distribution is None:
        raise QuestionValidationError("Question count must be 5, 7, or 10")
    if not job_targeted:
        distribution["Technical"] += distribution["Role-Specific"]
        del distribution["Role-Specific"]
    difficulty = {"Technical": "medium", "Project": "medium", "Scenario": "hard", "Deep Dive": "hard", "Role-Specific": "medium"}
    facts = _profile_facts(profile)
    seen: set[str] = set()
    output = []
    for item in items:
        if not isinstance(item, dict):
            raise QuestionValidationError("Each question must be an object")
        text = item.get("question")
        category = item.get("category")
        if not isinstance(text, str) or not text.strip() or len(text) > 500:
            raise QuestionValidationError("Question text is empty or exceeds the length limit")
        if not isinstance(category, str) or category not in allowed:
            raise QuestionValidationError("Question category is not supported")
        if category == "Role-Specific" and not job_targeted:
            raise QuestionValidationError("Role-Specific questions require supplied job context")
        question = text.strip().rstrip(" .!?") + "?"
        normalized = re.sub(r"\W+", " ", question.casefold()).strip()
        if any(_near_duplicate(question, previous) for previous in seen):
            raise QuestionValidationError("Duplicate or near-duplicate question")
        seen.add(normalized)
        concepts = _relevant_facts(question, facts)
        if not concepts:
            raise QuestionValidationError("Question was not grounded in supplied profile details")
        output.append({
            "question": question,
            "category": category,
            "difficulty": difficulty[category],
            "expected_concepts": concepts,
            "skill_tags": concepts,
        })

    if dict(Counter(item["category"] for item in output)) != distribution:
        raise QuestionValidationError("Response category distribution did not match the requested interview")
    return output

