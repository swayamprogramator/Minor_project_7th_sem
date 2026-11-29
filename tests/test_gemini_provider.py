"""Unit tests for Gemini's structured provider adapter; no live API calls."""

import json
import logging
from functools import wraps

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.services.ai.base import (
    AIInvalidResponse,
    AIModelUnavailable,
    AIProviderNotConfigured,
    AIProviderQuotaExceeded,
    AIProviderTimeout,
)
from app.services.ai.gemini import GeminiProvider
from app.services.ai.qwen import QwenProvider
from app.services.ai.schemas import GeneratedQuestions, category_distribution


def async_test(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        test_app = FastAPI()

        @test_app.get("/")
        async def run_test():
            await function(*args, **kwargs)
            return {"status": "ok"}

        with TestClient(test_app) as client:
            response = client.get("/")
            assert response.status_code == 200, response.text

    return wrapper


CATEGORIES = {
    5: ["Project", "Technical", "Scenario", "Deep Dive", "Role-Specific"],
    7: ["Project", "Technical", "Scenario", "Deep Dive", "Role-Specific", "Project", "Technical"],
    10: ["Project", "Technical", "Scenario", "Deep Dive", "Role-Specific"] * 2,
}
QUESTION_TEXT = [
    ("How did the Ledger API project use Python for request handling?", ["Ledger API", "Python"]),
    ("Which Python fundamentals mattered while developing the Ledger API?", ["Python"]),
    ("How would you diagnose a FastAPI failure in the Ledger API?", ["FastAPI", "Ledger API"]),
    ("What design tradeoff in the Ledger API would you investigate more deeply?", ["Ledger API"]),
    ("How do your FastAPI skills fit the Backend Engineer role?", ["FastAPI"]),
    ("Which Ledger API implementation choice affected request handling?", ["Ledger API"]),
    ("How did Python influence service boundaries in the Ledger API?", ["Python", "Ledger API"]),
    ("What FastAPI capability supported the Ledger API endpoints?", ["FastAPI"]),
    ("How would you improve error handling in the Ledger API?", ["Ledger API"]),
    ("Where could Python strengthen reliability in the Ledger API?", ["Python", "Ledger API"]),
]


def response_payload(count=5):
    return {"questions": [
        {
            "question": QUESTION_TEXT[index][0],
            "category": category,
            "difficulty": ("easy", "medium", "hard")[index % 3],
            "skill_tags": QUESTION_TEXT[index][1],
            "supporting_facts": [
                {"source": "resume", "section": "skills", "fact": tag}
                for tag in QUESTION_TEXT[index][1]
            ],
            "grounding_type": "resume_experience" if category in {"Project", "Deep Dive"} else "general_technical",
        }
        for index, category in enumerate(CATEGORIES[count])
    ]}


class MockAsyncClient:
    def __init__(self, handler):
        self.handler = handler

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def get(self, url, headers=None):
        return self.handler(httpx.Request("GET", url, headers=headers))

    async def post(self, url, headers=None, json=None):
        request = httpx.Request("POST", url, headers=headers, content=__import__("json").dumps(json).encode())
        return self.handler(request)


def provider_with(handler):
    return GeminiProvider(
        SecretStr("private-test-key"),
        "gemini-3.5-flash-lite",
        client_factory=lambda **kwargs: MockAsyncClient(handler),
    )


def test_optional_qwen_citations_normalize_skill_aliases():
    citations = QwenProvider._resume_citations(
        {"skill_tags": ["ReactJS", "HTML5", "CSS3", "GitHub"]},
        {"skills": ["react", "html", "css", "git"], "projects": []},
    )

    assert citations == [
        {"source": "resume", "section": "skills", "fact": "react"},
        {"source": "resume", "section": "skills", "fact": "html"},
        {"source": "resume", "section": "skills", "fact": "css"},
        {"source": "resume", "section": "skills", "fact": "git"},
    ]


def success_response(count=5):
    return httpx.Response(200, request=httpx.Request("POST", "https://unit.test"), json={
        "candidates": [{"content": {"parts": [{"text": json.dumps(response_payload(count))}]}}],
        "usageMetadata": {"promptTokenCount": 123, "candidatesTokenCount": count * 100},
    })


@pytest.mark.parametrize("count", [5, 7, 10])
@async_test
async def test_gemini_structured_generation_supports_requested_lengths(count, caplog):
    def handler(request):
        assert request.headers["x-goog-api-key"] == "private-test-key"
        assert "private-test-key" not in str(request.url)
        body = json.loads(request.content)
        assert body["generationConfig"]["responseMimeType"] == "application/json"
        assert body["generationConfig"]["maxOutputTokens"] == min(4096, count * 400)
        schema = body["generationConfig"]["responseSchema"]["properties"]["questions"]
        assert schema["minItems"] == schema["maxItems"] == count
        citation_section = schema["items"]["properties"]["supporting_facts"]["items"]["properties"]["section"]
        assert citation_section["enum"] == [
            "skills", "projects", "experience", "education", "domains", "job_role", "job_description",
        ]
        data = json.loads(body["contents"][0]["parts"][0]["text"])
        assert data["selected_job_role"] == "Backend Engineer"
        assert data["job_description"] == "Build Python APIs"
        assert data["job_targeted"] is True
        assert data["category_distribution"] == category_distribution(count)
        assert data["resume_skill_evidence"] == [
            {"source": "resume", "section": "skills", "fact": "Python"},
            {"source": "resume", "section": "skills", "fact": "FastAPI"},
        ]
        return success_response(count)

    caplog.set_level(logging.INFO)
    result = await provider_with(handler).generate_questions(
        {"skills": ["Python", "FastAPI"], "projects": ["Ledger API"]},
        job_role="Backend Engineer",
        job_description="Build Python APIs",
        count=count,
    )
    assert isinstance(result, GeneratedQuestions)
    assert len(result.questions) == count
    assert "Ledger API" not in caplog.text


@async_test
async def test_gemini_resume_only_prompt_excludes_role_specific_questions():
    def handler(request):
        body = json.loads(request.content)
        data = json.loads(body["contents"][0]["parts"][0]["text"])
        assert data["selected_job_role"] is None
        assert data["job_description"] is None
        assert data["job_targeted"] is False
        assert data["category_distribution"] == category_distribution(5, job_targeted=False)
        assert data["category_distribution"]["Role-Specific"] == 0
        instruction = " ".join(body["systemInstruction"]["parts"][0]["text"].split())
        assert "never generate Role-Specific" in instruction
        return success_response()

    result = await provider_with(handler).generate_questions(
        {"skills": ["Python"], "projects": ["Ledger API"]},
        job_role=None,
        job_description=None,
        count=5,
    )
    assert len(result.questions) == 5


@async_test
async def test_gemini_invalid_json_and_incomplete_output_are_rejected():
    api = provider_with(lambda request: httpx.Response(200, request=httpx.Request("POST", "https://unit.test"), json={"candidates": [{"content": {"parts": [{"text": "not json"}]}}]}))
    with pytest.raises(AIInvalidResponse):
        await api.generate_questions({"skills": ["Python"]}, job_role=None, job_description=None, count=5)

    api = provider_with(lambda request: success_response(5))
    with pytest.raises(AIInvalidResponse):
        await api.generate_questions({"skills": ["Python"]}, job_role=None, job_description=None, count=7)


@async_test
async def test_gemini_retries_malformed_output_once_then_accepts_valid_set():
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(200, request=request, json={"candidates": [{"content": {"parts": [{"text": "not json"}]}}]})
        body = success_response()
        body.request = request
        return body

    result = await provider_with(handler).generate_questions(
        {"skills": ["Python"]}, job_role=None, job_description=None, count=5
    )
    assert len(result.questions) == 5
    assert calls == 2


@async_test
async def test_gemini_regeneration_includes_backend_grounding_feedback():
    feedback = "Question 3 mentioned PostgreSQL without citing a supporting experience fact."

    def handler(request):
        body = json.loads(request.content)
        data = json.loads(body["contents"][0]["parts"][0]["text"])
        assert data["grounding_validation_feedback"] == feedback
        return success_response()

    result = await provider_with(handler).regenerate_questions(
        {"skills": ["Python"], "projects": ["Inventory API"]},
        job_role=None,
        job_description=None,
        count=5,
        validation_feedback=feedback,
    )

    assert len(result.questions) == 5


@pytest.mark.parametrize("status,expected", [(400, AIProviderNotConfigured), (401, AIProviderNotConfigured), (403, AIProviderNotConfigured), (404, AIModelUnavailable), (429, AIProviderQuotaExceeded)])
@async_test
async def test_gemini_api_errors_are_safely_classified_without_retry(status, expected):
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        message = "API key not valid" if status == 400 else "sensitive upstream details"
        return httpx.Response(status, request=httpx.Request("POST", "https://unit.test"), json={"error": {"message": message}})

    with pytest.raises(expected) as error:
        await provider_with(handler).generate_questions({"skills": ["Python"]}, job_role=None, job_description=None, count=5)
    assert "sensitive upstream details" not in str(error.value)
    assert "API key not valid" not in str(error.value)
    assert calls == 1


@async_test
async def test_gemini_retries_transient_server_failure_once():
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(503, request=httpx.Request("POST", "https://unit.test")) if calls == 1 else success_response()

    result = await provider_with(handler).generate_questions({"skills": ["Python"]}, job_role=None, job_description=None, count=5)
    assert len(result.questions) == 5
    assert calls == 2


@async_test
async def test_gemini_connectivity_check_uses_model_metadata_only():
    calls = []

    def handler(request):
        calls.append((request.method, str(request.url)))
        return httpx.Response(200, request=request, json={"name": "models/gemini-3.5-flash-lite"})

    await provider_with(handler).check_connection()
    assert calls == [("GET", "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite")]


@async_test
async def test_gemini_timeout_is_classified_and_empty_key_fails_before_network():
    missing = GeminiProvider(None, "gemini-3.5-flash-lite", client_factory=lambda **kwargs: None)
    with pytest.raises(AIProviderNotConfigured):
        await missing.generate_questions({"skills": ["Python"]}, job_role=None, job_description=None, count=5)

    def timeout_handler(request):
        raise httpx.ReadTimeout("sensitive request details")

    with pytest.raises(AIProviderTimeout):
        await provider_with(timeout_handler).generate_questions({"skills": ["Python"]}, job_role=None, job_description=None, count=5)
