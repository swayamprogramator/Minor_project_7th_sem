"""Explainable evidence-coverage analysis for submitted written answers."""

from __future__ import annotations

import re

from fastapi import FastAPI
from pydantic import BaseModel, Field, field_validator

app = FastAPI(title="Interview Answer Evidence Service", version="0.2.0")


class EvaluationRequest(BaseModel):
    answer: str = Field(min_length=1, max_length=10000)
    expected_concepts: list[str] = Field(min_length=1, max_length=20)

    @field_validator("answer")
    @classmethod
    def answer_must_contain_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Answer must contain non-whitespace text")
        return value

    @field_validator("expected_concepts")
    @classmethod
    def concepts_must_contain_text(cls, values: list[str]) -> list[str]:
        if any(not value.strip() for value in values):
            raise ValueError("Expected concepts must not be empty")
        return values


@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    return {"status": "ok", "service": "confidence-service"}


@app.post("/evaluate-answer", tags=["evaluation"])
def evaluate_answer(request: EvaluationRequest) -> dict[str, object]:
    """Report literal concept coverage only; this does not score correctness or confidence."""
    normalized_answer = re.sub(r"\s+", " ", request.answer.casefold()).strip()
    concepts = list(dict.fromkeys(concept.strip() for concept in request.expected_concepts if concept.strip()))
    matched = [concept for concept in concepts if concept.casefold() in normalized_answer]
    missing = [concept for concept in concepts if concept.casefold() not in normalized_answer]
    coverage = len(matched) / len(concepts) if concepts else 0.0
    return {
        "evidence_coverage": coverage,
        "matched_concepts": matched,
        "missing_concepts": missing,
        "method": "case-insensitive literal phrase coverage",
        "limitation": "Coverage is not semantic correctness, answer quality, confidence, or a hiring recommendation.",
    }
