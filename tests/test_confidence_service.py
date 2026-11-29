"""Tests for explainable literal evidence coverage, not subjective confidence."""

import importlib.util
from pathlib import Path


SERVICE_PATH = Path(__file__).resolve().parents[1] / "confidence-service" / "app" / "main.py"
spec = importlib.util.spec_from_file_location("confidence_service_app", SERVICE_PATH)
confidence_app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(confidence_app)


def test_evaluation_reports_literal_concept_coverage_and_caveat():
    result = confidence_app.evaluate_answer(confidence_app.EvaluationRequest(
        answer="I used Python to build the API.",
        expected_concepts=["Python", "FastAPI"],
    ))
    assert result["evidence_coverage"] == 0.5
    assert result["matched_concepts"] == ["Python"]
    assert result["missing_concepts"] == ["FastAPI"]
    assert "not semantic correctness" in result["limitation"]
