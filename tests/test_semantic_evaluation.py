"""Gemini semantic-answer tests use only mocked HTTP responses."""

import json

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from app.services.ai.base import AIInvalidResponse, AIProviderQuotaExceeded, AIProviderTimeout
from app.services.ai.gemini import GeminiProvider, _EVALUATION_INSTRUCTION
from app.services.ai.schemas import AnswerEvaluation


def async_test(function):
    def wrapper(*args, **kwargs):
        coroutine = function(*args, **kwargs)
        try:
            coroutine.send(None)
        except StopIteration:
            return
        raise AssertionError("The mocked provider unexpectedly attempted asynchronous I/O")

    return wrapper


def evaluation_payload(**updates):
    result = {
        "technical_correctness": 8,
        "conceptual_understanding": 7,
        "relevance": 9,
        "completeness": 6,
        "practical_application": 7,
        "communication_clarity": 8,
        "strengths": ["Explains the main idea in their own words"],
        "missing_concepts": ["Failure recovery detail"],
        "technical_inaccuracies": [],
        "improvement_suggestions": ["Explain the failure case and tradeoff."],
        "stronger_answer_example": "I would validate the request, handle failures, and test recovery.",
        "summary": "The answer shows relevant understanding despite different terminology.",
        "follow_up_recommended": True,
        "follow_up_question": "How would you test recovery from that failure?",
    }
    result.update(updates)
    return result


class MockAsyncClient:
    def __init__(self, handler, **kwargs):
        self.handler = handler
        self.kwargs = kwargs

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, headers=None, json=None):
        request = httpx.Request("POST", url, headers=headers, content=__import__("json").dumps(json).encode())
        return self.handler(request)


def provider(handler, timeout=60):
    return GeminiProvider(
        SecretStr("private-test-key"),
        "gemini-3.5-flash-lite",
        client_factory=lambda **kwargs: MockAsyncClient(handler, **kwargs),
        request_timeout_seconds=timeout,
    )


def success_response(request, data=None):
    return httpx.Response(200, request=request, json={
        "candidates": [{"content": {"parts": [{"text": json.dumps(data or evaluation_payload())}]}}],
        "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 200},
    })


@pytest.mark.parametrize("scores,expected", [
    ((8, 7, 9, 6, 7, 8), 7.5),
    ((0, 0, 0, 0, 0, 0), 0.0),
    ((10, 10, 10, 10, 10, 10), 10.0),
])
def test_answer_evaluation_scores_are_bounded_and_weighted(scores, expected):
    keys = (
        "technical_correctness", "conceptual_understanding", "relevance", "completeness",
        "practical_application", "communication_clarity",
    )
    evaluation = AnswerEvaluation(**evaluation_payload(**dict(zip(keys, scores, strict=True))))
    assert evaluation.overall_score == expected
    assert evaluation.model_dump()["overall_score"] == expected


@async_test
async def test_semantic_provider_sends_context_and_accepts_synonym_based_answer():
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        return success_response(request)

    context = {
        "question": "How did you handle failures in your API project?",
        "category": "Project",
        "difficulty": "medium",
        "related_skills": ["Python", "FastAPI"],
        "candidate_resume_profile": {"projects": ["Ledger API: implemented request validation"]},
        "resume_facts": [{"section": "projects", "fact": "Ledger API: implemented request validation"}],
        "supporting_facts": [{"source": "resume", "section": "projects", "fact": "Ledger API: implemented request validation"}],
        "grounding_status": "cited",
        "grounding_type": "resume_experience",
        "target_job_role": "Backend Engineer",
        "job_description": "Build reliable API services",
        "candidate_answer": "I rejected malformed requests and returned a client error before processing.",
    }
    evaluation = await provider(handler).evaluate_answer(context)
    request = calls[0]
    submitted_context = json.loads(request["contents"][0]["parts"][0]["text"])
    assert submitted_context == context
    assert request["generationConfig"]["responseMimeType"] == "application/json"
    assert request["generationConfig"]["responseSchema"]["required"]
    assert evaluation.technical_correctness == 8
    assert evaluation.overall_score == 7.5
    assert "Do not score keyword density" in _EVALUATION_INSTRUCTION
    normalized_instruction = " ".join(_EVALUATION_INSTRUCTION.split()).casefold()
    assert "do not infer spoken communication or confidence" in normalized_instruction
    assert "claims not supported by the resume as unverified" in _EVALUATION_INSTRUCTION
    assert "do not invent first-person experiences or achievements" in _EVALUATION_INSTRUCTION
    assert "resume_facts" in submitted_context


def test_keyword_heavy_but_incorrect_evaluation_can_report_inaccuracy():
    payload = evaluation_payload(
        technical_correctness=1,
        conceptual_understanding=1,
        technical_inaccuracies=["The answer claims HTTP 404 means the server crashed."],
        strengths=[],
        follow_up_recommended=False,
        follow_up_question=None,
    )
    response = AnswerEvaluation.model_validate(payload)
    assert response.technical_correctness == 1
    assert response.technical_inaccuracies


def test_partially_correct_short_response_is_valid_and_feedback_is_constructive():
    response = AnswerEvaluation.model_validate(evaluation_payload(
        technical_correctness=5,
        completeness=3,
        missing_concepts=["Retry behavior", "Failure isolation"],
    ))
    assert response.overall_score < 7.5
    assert len(response.improvement_suggestions) > 0


@async_test
async def test_invalid_structured_output_is_rejected_without_echoing_provider_content():
    def handler(request):
        return httpx.Response(200, request=request, json={"candidates": [{"content": {"parts": [{"text": '{"technical_correctness": "private invalid content"}'}]}}]})

    with pytest.raises(AIInvalidResponse) as raised:
        await provider(handler).evaluate_answer({"candidate_answer": "private candidate answer"})
    assert "private" not in str(raised.value)


@async_test
async def test_quota_and_timeout_are_classified_with_reasonable_connect_timeout():
    def quota(request):
        return httpx.Response(429, request=request, json={"error": {"message": "sensitive details"}})

    p = provider(quota, timeout=42)
    with pytest.raises(AIProviderQuotaExceeded):
        await p.evaluate_answer({})

    clients = []

    def timeout_handler(request):
        raise httpx.ReadTimeout("candidate text must not be returned")

    def make_client(**kwargs):
        clients.append(kwargs["timeout"])
        return MockAsyncClient(timeout_handler)

    p = GeminiProvider(SecretStr("private-test-key"), "gemini-3.5-flash-lite", client_factory=make_client, request_timeout_seconds=42)
    with pytest.raises(AIProviderTimeout):
        await p.evaluate_answer({})
    assert clients[0].read == 42
    assert clients[0].connect == 10


def test_followup_consistency_and_score_bounds_are_validated():
    with pytest.raises(ValidationError):
        AnswerEvaluation.model_validate(evaluation_payload(follow_up_recommended=True, follow_up_question=None))
    with pytest.raises(ValidationError):
        AnswerEvaluation.model_validate(evaluation_payload(technical_correctness=11))
