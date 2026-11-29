"""Synthetic API tests using an isolated in-memory SQLite database."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from pydantic import SecretStr
from fastapi import HTTPException

from app.db.base import Base
from app import main as backend_main
from app.main import app, get_db
from app.services.auth import get_current_user
from app.services.ai import get_ai_provider
from app.services.ai.base import AIInvalidResponse, AIProviderQuotaExceeded
from app.services.ai.schemas import AnswerEvaluation, GeneratedQuestions, category_distribution
from app.models import Answer, Candidate, FinalReport, InterviewSession, QuestionAsked, ResumeProfile, User


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with TestingSession() as seed:
        seeded_user = User(id=1, email="tester@example.test", full_name="Synthetic Tester", password_hash="test-only")
        seed.add(seeded_user)
        seed.commit()

    def override_get_db():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = lambda: User(id=1, email="tester@example.test", full_name="Synthetic Tester", password_hash="test-only")
    monkeypatch.setattr("app.main.UPLOAD_DIR", tmp_path / "stored")
    with TestClient(app) as test_client:
        yield test_client, TestingSession
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
    engine.dispose()


def docx_bytes() -> bytes:
    from docx import Document

    document = Document()
    for line in [
        "Synthetic Candidate",
        "Skills:",
        "Python, FastAPI",
        "Projects:",
        "Ledger API: Built a FastAPI service with Python.",
        "Education:",
        "BSc Computer Science",
    ]:
        document.add_paragraph(line)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def response_for_count(
    count: int,
    profile: dict[str, list[str]] | None = None,
    *,
    job_role: str | None = None,
    job_description: str | None = None,
) -> dict:
    profile = profile or {
        "skills": ["Python", "FastAPI"], "projects": ["Ledger API: Built a FastAPI service with Python."],
        "experience": [], "education": [], "domains": [],
    }
    project_fact = next((value for value in profile["projects"] if "ledger api" in value.casefold()), profile["projects"][0])
    python_fact = next((value for value in profile["skills"] if "python" in value.casefold()), profile["skills"][0])
    fastapi_fact = next((value for value in profile["skills"] if "fastapi" in value.casefold()), profile["skills"][0])
    job_targeted = bool(job_role or job_description)
    categories = ["Project", "Technical", "Scenario", "Deep Dive", "Role-Specific" if job_targeted else "Technical"]
    if count >= 7:
        categories += ["Project", "Technical"]
    if count == 10:
        categories += ["Scenario", "Deep Dive", "Role-Specific" if job_targeted else "Technical"]
    role_citations = []
    role_question = "How could FastAPI skills support reliable backend services?"
    role_grounding = "general_technical"
    role_fact = next((part.strip() for part in __import__("re").split(r"(?:\r?\n)+|(?<=[.!?])\s+", job_description or "") if len(part.strip()) >= 8), None)
    if job_role:
        role_question = f"How do your FastAPI skills align with the {job_role} role?"
        role_grounding = "job_fit"
        role_citations.append({"source": "job_role", "section": "job_role", "fact": job_role})
        if role_fact:
            role_citations.append({"source": "job_description", "section": "job_description", "fact": role_fact})
    elif role_fact:
        role_question = "How do your FastAPI skills align with this role's API requirements?"
        role_grounding = "job_fit"
        role_citations.append({"source": "job_description", "section": "job_description", "fact": role_fact})
    templates = [
        ("How did the Ledger API project use Python for request handling?", ["Ledger API", "Python"], [{"source": "resume", "section": "projects", "fact": project_fact}, {"source": "resume", "section": "skills", "fact": python_fact}], "resume_experience"),
        ("Which Python fundamentals matter when building reliable services?", ["Python"], [{"source": "resume", "section": "skills", "fact": python_fact}], "general_technical"),
        ("How would you diagnose a FastAPI failure in your service?", ["FastAPI"], [{"source": "resume", "section": "skills", "fact": fastapi_fact}], "general_technical"),
        ("What design tradeoff in the Ledger API would you examine more deeply?", ["Ledger API"], [{"source": "resume", "section": "projects", "fact": project_fact}], "resume_experience"),
        (role_question, ["FastAPI"], [{"source": "resume", "section": "skills", "fact": fastapi_fact}, *role_citations], role_grounding),
        ("Which Ledger API behavior would you validate first?", ["Ledger API"], [{"source": "resume", "section": "projects", "fact": project_fact}], "resume_experience"),
        ("What FastAPI feature supports request validation?", ["FastAPI"], [{"source": "resume", "section": "skills", "fact": fastapi_fact}], "general_technical"),
        ("How could Python help diagnose a failed service request?", ["Python"], [{"source": "resume", "section": "skills", "fact": python_fact}], "general_technical"),
        ("What service boundary in the Ledger API would you revisit?", ["Ledger API"], [{"source": "resume", "section": "projects", "fact": project_fact}], "resume_experience"),
        (("Which FastAPI practice would you prioritize for this role?" if job_targeted else "Which FastAPI practice would you prioritize for a service?"), ["FastAPI"], [{"source": "resume", "section": "skills", "fact": fastapi_fact}, *role_citations], role_grounding),
    ]
    return {"questions": [
        {"question": templates[index][0], "category": category,
         "difficulty": ("easy", "medium", "hard")[index % 3], "skill_tags": templates[index][1],
         "supporting_facts": templates[index][2], "grounding_type": templates[index][3]}
        for index, category in enumerate(categories[:count])
    ]}


def questions_response(profile: dict[str, list[str]] | None = None, *, job_role=None, job_description=None) -> dict:
    return response_for_count(5, profile, job_role=job_role, job_description=job_description)


class FakeQuestionProvider:
    name = "gemini"

    def __init__(self, failure=None):
        self.failure = failure
        self.job_role = None
        self.job_description = None
        self.requested_count = None
        self.evaluation_context = None
        self.evaluation_failure = None
        self.evaluation_calls = 0
        self.evaluation_contexts = []
        self.profiles_seen = []
        self.requests_seen = []

    async def check_connection(self):
        return None

    async def generate_questions(self, profile, *, job_role, job_description, count):
        self.profiles_seen.append({key: list(values) for key, values in profile.items()})
        self.requests_seen.append({"job_role": job_role, "job_description": job_description, "count": count})
        self.job_role = job_role
        self.job_description = job_description
        self.requested_count = count
        if self.failure:
            raise self.failure
        return GeneratedQuestions.model_validate(response_for_count(
            count, profile, job_role=job_role, job_description=job_description,
        ))

    async def evaluate_answer(self, context):
        self.evaluation_calls += 1
        self.evaluation_context = context
        self.evaluation_contexts.append(context.copy())
        if self.evaluation_failure:
            raise self.evaluation_failure
        return AnswerEvaluation(
            technical_correctness=8, conceptual_understanding=7, relevance=9,
            completeness=6, practical_application=7, communication_clarity=8,
            strengths=["Explains the API approach"], missing_concepts=["Error handling detail"],
            technical_inaccuracies=[], improvement_suggestions=["Explain the failure path."],
            stronger_answer_example="I would validate input, handle failures, and test the behavior.",
            summary="Relevant explanation with room to expand on failure handling.",
            follow_up_recommended=True,
            follow_up_question="How would you test the failure path in this API?",
        )


def add_candidate_and_sessions(session, *, skills=None, projects=None, session_count=1):
    candidate = Candidate(name="Synthetic Candidate", owner_user_id=1, resume_file_path=None)
    session.add(candidate)
    session.flush()
    session.add(ResumeProfile(
        candidate_id=candidate.id,
        skills=skills or ["Python", "FastAPI"],
        experience=[],
        education=["Computer Science"],
        projects=projects or ["Ledger API: Built a FastAPI service with Python."],
        domain_tags=["backend"],
    ))
    interviews = [InterviewSession(candidate_id=candidate.id, status="active") for _ in range(session_count)]
    session.add_all(interviews)
    session.flush()
    return candidate.id, [item.id for item in interviews]


def stored_evaluation(score: int) -> dict:
    return {
        "technical_correctness": score,
        "conceptual_understanding": score,
        "relevance": score,
        "completeness": score,
        "practical_application": score,
        "communication_clarity": score,
        "overall_score": float(score),
        "summary": "Synthetic test evaluation",
    }


def add_answered_primary_set(session, session_id: int, score: int, *, duplicate_first=False):
    questions = []
    answers = []
    for index in range(5):
        question = QuestionAsked(
            session_id=session_id,
            question_text=f"Synthetic primary question {index + 1}",
            expected_concepts=["Python"],
            difficulty="medium",
            category="Technical",
            is_followup=False,
        )
        session.add(question)
        session.flush()
        if index == 0 and duplicate_first:
            session.add(Answer(question_id=question.id, transcript_text="Earlier response", evaluation_json=stored_evaluation(10), evaluation_status="completed"))
            session.flush()
        answer = Answer(
            question_id=question.id,
            transcript_text=f"Synthetic answer {index + 1}",
            evaluation_json=stored_evaluation(score),
            evaluation_status="completed",
        )
        session.add(answer)
        session.flush()
        questions.append(question)
        answers.append(answer)
    return questions, answers


def create_interview_for_completion(api, session_factory, *, answered_count=5, followup=False, followup_answer=False, pending=False):
    uploaded = api.post("/resume/upload", files={"file": ("synthetic.docx", docx_bytes(), "application/docx")})
    assert uploaded.status_code == 200, uploaded.text
    session_id = uploaded.json()["session_id"]
    evaluation = {
        "technical_correctness": 8,
        "conceptual_understanding": 7,
        "relevance": 9,
        "completeness": 6,
        "practical_application": 7,
        "communication_clarity": 8,
        "overall_score": 7.5,
        "summary": "Synthetic evaluation",
    }
    with session_factory() as session:
        questions = [
            QuestionAsked(
                session_id=session_id,
                question_text=f"Primary question {index + 1}",
                expected_concepts=["Python"],
                difficulty="medium",
                category="Technical",
                is_followup=False,
            )
            for index in range(5)
        ]
        session.add_all(questions)
        session.flush()
        for index, question in enumerate(questions[:answered_count]):
            session.add(Answer(
                question_id=question.id,
                transcript_text=f"Answer {index + 1}",
                evaluation_json=None if pending and index == 0 else evaluation,
                legacy_evaluation_json={"evidence_coverage": 0.5} if pending and index == 0 else None,
                evaluation_status="evaluating" if pending and index == 0 else "completed",
                evaluation_started_at=datetime.now(timezone.utc) if pending and index == 0 else None,
            ))
        followup_question = None
        if followup:
            followup_question = QuestionAsked(
                session_id=session_id,
                parent_question_id=questions[-1].id,
                question_text="Optional follow-up",
                expected_concepts=["Python"],
                difficulty="hard",
                category="Deep Dive",
                is_followup=True,
            )
            session.add(followup_question)
            session.flush()
            if followup_answer:
                session.add(Answer(
                    question_id=followup_question.id,
                    transcript_text="Follow-up answer",
                    evaluation_json=evaluation,
                    evaluation_status="completed",
                ))
        session.commit()
    return session_id


class FakeAsyncClient:
    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def get(self, url):
        return httpx.Response(200, request=httpx.Request("GET", url), json={"status": "ok"})

    async def post(self, url, json):
        if url.endswith("/generate-questions"):
            return httpx.Response(200, request=httpx.Request("POST", url), json=questions_response())
        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "evidence_coverage": 0.5,
            "matched_concepts": ["Python"],
            "missing_concepts": ["Ledger API"],
            "method": "case-insensitive literal phrase coverage",
            "limitation": "Coverage is not semantic correctness.",
        })


def test_upload_persists_profile_education_and_unique_files(client, monkeypatch):
    api, session_factory = client
    first = api.post("/resume/upload", files={"file": ("candidate.docx", docx_bytes(), "application/docx")})
    second = api.post("/resume/upload", files={"file": ("candidate.docx", docx_bytes(), "application/docx")})

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert first.json()["candidate_name"] == "Synthetic Candidate"
    assert first.json()["education"] == ["BSc Computer Science"]
    with session_factory() as session:
        candidates = session.scalars(select(Candidate).order_by(Candidate.id)).all()
        profiles = session.scalars(select(ResumeProfile).order_by(ResumeProfile.id)).all()
        sessions = session.scalars(select(InterviewSession).order_by(InterviewSession.id)).all()
        assert len(candidates) == len(profiles) == len(sessions) == 2
        assert candidates[0].resume_file_path != candidates[1].resume_file_path
        assert all(Path(candidate.resume_file_path).is_file() for candidate in candidates)


def test_upload_rejects_bad_extension_and_oversized_document(client, monkeypatch):
    api, _ = client
    bad_type = api.post("/resume/upload", files={"file": ("resume.txt", b"text", "text/plain")})
    assert bad_type.status_code == 400
    invalid_docx = api.post("/resume/upload", files={"file": ("resume.docx", b"PK invalid", "application/docx")})
    assert invalid_docx.status_code == 400

    monkeypatch.setattr("app.main.settings.max_upload_size_bytes", 8)
    too_large = api.post("/resume/upload", files={"file": ("resume.docx", b"PK" + b"x" * 20, "application/docx")})
    assert too_large.status_code == 413


def test_generate_questions_persist_retrieve_and_save_answer(client, monkeypatch):
    api, session_factory = client
    monkeypatch.setattr("app.main.httpx.AsyncClient", FakeAsyncClient)
    provider = FakeQuestionProvider()
    app.dependency_overrides[get_ai_provider] = lambda: provider
    uploaded = api.post("/resume/upload", files={"file": ("synthetic.docx", docx_bytes(), "application/docx")})
    assert uploaded.status_code == 200
    ids = uploaded.json()
    generated = api.post("/interview/generate", json={
        "candidate_id": ids["candidate_id"], "session_id": ids["session_id"],
        "job_role": "Backend Engineer", "job_description": "Build Python APIs", 
    })
    assert generated.status_code == 200, generated.text
    assert generated.json()["generator"] == "gemini"
    assert provider.job_role == "Backend Engineer"
    assert provider.job_description == "Build Python APIs"
    assert provider.requested_count == 5
    assert len(generated.json()["questions"]) == 5
    assert {question["category"] for question in generated.json()["questions"]} == {"Technical", "Project", "Scenario", "Deep Dive", "Role-Specific"}

    retrieved = api.get(f"/interview/{ids['session_id']}/questions")
    assert retrieved.status_code == 200
    assert len(retrieved.json()["questions"]) == 5
    first_question = retrieved.json()["questions"][0]
    answer_result = api.post(f"/interview/{ids['session_id']}/answers", json={
        "question_id": first_question["id"], "answer": "I used Python to build it.",
    })
    assert answer_result.status_code == 200, answer_result.text
    assert answer_result.json()["evaluation"]["overall_score"] == 7.5
    assert answer_result.json()["evaluation_status"] == "completed"
    assert answer_result.json()["follow_up_question"]["is_followup"] is True
    assert provider.evaluation_context["target_job_role"] == "Backend Engineer"
    assert provider.evaluation_context["job_description"] is None
    assert provider.evaluation_context["candidate_answer"] == "I used Python to build it."
    assert provider.evaluation_context["category"] == first_question["category"]
    assert provider.evaluation_context["difficulty"] == first_question["difficulty"]
    assert provider.evaluation_context["related_skills"] == first_question["expected_concepts"]
    assert provider.evaluation_context["question_id"] == first_question["id"]
    assert provider.evaluation_context["session_id"] == ids["session_id"]
    assert provider.evaluation_context["supporting_facts"] == first_question["supporting_facts"]
    assert provider.evaluation_context["grounding_status"] == "cited"
    assert provider.evaluation_context["original_question"] == first_question["question"]
    assert all("Alzheimer" not in fact for facts in provider.evaluation_context["candidate_resume_profile"].values() for fact in facts)
    session_detail = api.get(f"/interview/{ids['session_id']}")
    assert session_detail.status_code == 200
    question_detail = next(item for item in session_detail.json()["questions"] if item["id"] == first_question["id"])
    assert question_detail["answers"][0]["evaluation"]["overall_score"] == 7.5
    assert len(question_detail["follow_ups"]) == 1
    assert question_detail["follow_ups"][0]["parent_question_id"] == first_question["id"]
    duplicate_generation = api.post("/interview/generate", json={
        "candidate_id": ids["candidate_id"], "session_id": ids["session_id"],
    })
    assert duplicate_generation.status_code == 409
    with session_factory() as session:
        assert len(session.scalars(select(QuestionAsked).where(QuestionAsked.is_followup.is_(False))).all()) == 5
        assert len(session.scalars(select(QuestionAsked).where(QuestionAsked.is_followup.is_(True))).all()) == 1
        saved_answer = session.scalar(select(Answer))
        assert saved_answer is not None
        assert saved_answer.evaluation_json["technical_correctness"] == 8
        assert saved_answer.evaluation_status == "completed"


def test_resume_only_generation_uses_resume_only_distribution_and_persists_no_job_context(client):
    api, session_factory = client
    provider = FakeQuestionProvider()
    app.dependency_overrides[get_ai_provider] = lambda: provider
    uploaded = api.post("/resume/upload", files={"file": ("synthetic.docx", docx_bytes(), "application/docx")})
    ids = uploaded.json()

    response = api.post("/interview/generate", json={
        "candidate_id": ids["candidate_id"], "session_id": ids["session_id"],
    })

    assert response.status_code == 200, response.text
    questions = response.json()["questions"]
    assert len(questions) == 5
    assert [item["category"] for item in questions] == [
        "Project", "Technical", "Scenario", "Deep Dive", "Technical",
    ]
    assert all(item["grounding_type"] != "job_fit" for item in questions)
    assert all(item["supporting_facts"] for item in questions)
    assert provider.requests_seen == [{"job_role": None, "job_description": None, "count": 5}]
    with session_factory() as session:
        interview = session.get(InterviewSession, ids["session_id"])
        assert interview.job_role is None
        assert interview.job_description is None


@pytest.mark.parametrize("job_role,job_description", [
    ("Python Developer", None),
    (None, "Build Python APIs and maintain reliable services."),
])
def test_role_only_and_description_only_generation_both_ground_role_context(client, job_role, job_description):
    api, _ = client
    app.dependency_overrides[get_ai_provider] = FakeQuestionProvider
    uploaded = api.post("/resume/upload", files={"file": ("synthetic.docx", docx_bytes(), "application/docx")})
    ids = uploaded.json()
    response = api.post("/interview/generate", json={
        "candidate_id": ids["candidate_id"], "session_id": ids["session_id"],
        "job_role": job_role, "job_description": job_description,
    })
    assert response.status_code == 200, response.text
    role_question = next(item for item in response.json()["questions"] if item["category"] == "Role-Specific")
    sources = {item["source"] for item in role_question["supporting_facts"]}
    assert "resume" in sources
    assert sources & {"job_role", "job_description"}


def test_two_candidates_never_share_resume_context_during_generation(client):
    api, session_factory = client
    captured_profiles = []

    class CaptureProvider(FakeQuestionProvider):
        async def generate_questions(self, profile, *, job_role, job_description, count):
            captured_profiles.append({key: list(value) for key, value in profile.items()})
            raise AIInvalidResponse("synthetic stop after verifying request context")

    app.dependency_overrides[get_ai_provider] = CaptureProvider
    with session_factory() as session:
        first_candidate, first_sessions = add_candidate_and_sessions(
            session, skills=["Python"], projects=["Ledger API"]
        )
        second_candidate, second_sessions = add_candidate_and_sessions(
            session, skills=["Java"], projects=["Inventory Service"]
        )
        session.commit()

    first = api.post("/interview/generate", json={"candidate_id": first_candidate, "session_id": first_sessions[0]})
    second = api.post("/interview/generate", json={"candidate_id": second_candidate, "session_id": second_sessions[0]})

    assert first.status_code == second.status_code == 502
    assert captured_profiles[0]["skills"] == ["Python"]
    assert captured_profiles[0]["projects"] == ["Ledger API"]
    assert captured_profiles[1]["skills"] == ["Java"]
    assert captured_profiles[1]["projects"] == ["Inventory Service"]


def test_two_sessions_for_same_candidate_keep_job_context_isolated(client):
    api, session_factory = client
    provider = FakeQuestionProvider()
    app.dependency_overrides[get_ai_provider] = lambda: provider
    with session_factory() as session:
        candidate_id, session_ids = add_candidate_and_sessions(session, session_count=2)
        session.commit()

    first_role, first_description = "Backend Engineer", "Build Python APIs."
    second_role, second_description = "Data Analyst", "Analyze operational datasets."
    first = api.post("/interview/generate", json={
        "candidate_id": candidate_id, "session_id": session_ids[0],
        "job_role": first_role, "job_description": first_description,
    })
    second = api.post("/interview/generate", json={
        "candidate_id": candidate_id, "session_id": session_ids[1],
        "job_role": second_role, "job_description": second_description,
    })

    assert first.status_code == second.status_code == 200
    assert provider.requests_seen == [
        {"job_role": first_role, "job_description": first_description, "count": 5},
        {"job_role": second_role, "job_description": second_description, "count": 5},
    ]
    first_role_question = next(item for item in first.json()["questions"] if item["category"] == "Role-Specific")
    second_role_question = next(item for item in second.json()["questions"] if item["category"] == "Role-Specific")
    first_answer = api.post(f"/interview/{session_ids[0]}/answers", json={
        "question_id": first_role_question["id"], "answer": "I would apply the role requirements to my API work.",
    })
    second_answer = api.post(f"/interview/{session_ids[1]}/answers", json={
        "question_id": second_role_question["id"], "answer": "I would analyze the role requirements against the data workflow.",
    })
    assert first_answer.status_code == second_answer.status_code == 200
    assert [context["session_id"] for context in provider.evaluation_contexts] == session_ids
    assert [context["target_job_role"] for context in provider.evaluation_contexts] == [first_role, second_role]
    assert [context["job_description"] for context in provider.evaluation_contexts] == [
        first_description, second_description,
    ]
    with session_factory() as session:
        first_session = session.get(InterviewSession, session_ids[0])
        second_session = session.get(InterviewSession, session_ids[1])
        assert (first_session.job_role, first_session.job_description) == (first_role, first_description)
        assert (second_session.job_role, second_session.job_description) == (second_role, second_description)


def test_question_from_one_session_cannot_be_answered_in_another(client, monkeypatch):
    api, session_factory = client
    provider = FakeQuestionProvider()
    app.dependency_overrides[get_ai_provider] = lambda: provider
    with session_factory() as session:
        _, session_ids = add_candidate_and_sessions(session, session_count=2)
        question_a = QuestionAsked(
            session_id=session_ids[0], question_text="How did you use Python in the Ledger API project?",
            expected_concepts=["Python"], difficulty="medium", category="Project", is_followup=False,
        )
        question_b = QuestionAsked(
            session_id=session_ids[1], question_text="How did you use Python in the Ledger API project?",
            expected_concepts=["Python"], difficulty="medium", category="Project", is_followup=False,
        )
        session.add_all([question_a, question_b])
        session.flush()
        wrong_session_child = QuestionAsked(
            session_id=session_ids[1], parent_question_id=question_a.id,
            question_text="Cross-session child must not be visible.", expected_concepts=["Python"],
            difficulty="medium", category="Project", is_followup=True,
        )
        session.add(wrong_session_child)
        session.commit()
        question_a_id = question_a.id

    denied = api.post(f"/interview/{session_ids[1]}/answers", json={
        "question_id": question_a_id, "answer": "This answer must not be accepted.",
    })
    session_a = api.get(f"/interview/{session_ids[0]}").json()

    assert denied.status_code == 404
    assert provider.evaluation_calls == 0
    assert all(not question["follow_ups"] for question in session_a["questions"])
    with session_factory() as session:
        assert session.scalars(select(Answer)).all() == []


def test_report_uses_only_latest_answers_and_evaluations_from_its_session(client):
    api, session_factory = client
    with session_factory() as session:
        _, session_ids = add_candidate_and_sessions(session, session_count=2)
        foreign_questions, _ = add_answered_primary_set(session, session_ids[0], score=10)
        own_questions, own_answers = add_answered_primary_set(session, session_ids[1], score=2, duplicate_first=True)
        foreign_followup = QuestionAsked(
            session_id=session_ids[0], parent_question_id=foreign_questions[0].id,
            question_text="Foreign follow-up", expected_concepts=["Python"], difficulty="hard",
            category="Deep Dive", is_followup=True,
        )
        own_followup = QuestionAsked(
            session_id=session_ids[1], parent_question_id=own_questions[0].id,
            question_text="Own follow-up", expected_concepts=["Python"], difficulty="hard",
            category="Deep Dive", is_followup=True,
        )
        session.add_all([foreign_followup, own_followup])
        session.flush()
        session.add(Answer(
            question_id=own_followup.id, transcript_text="Follow-up answer",
            evaluation_json=stored_evaluation(10), evaluation_status="completed",
        ))
        session.commit()
        own_question_ids = {question.id for question in own_questions}
        own_latest_answer_ids = {answer.id for answer in own_answers}
        own_first_question_id = own_questions[0].id

    response = api.post(f"/interview/{session_ids[1]}/complete")

    assert response.status_code == 200, response.text
    summary = response.json()["summary"]
    assert response.json()["overall_score"] == 2.0
    assert summary["semantic_evaluation_count"] == 5
    assert summary["evaluation_unavailable_count"] == 0
    assert {item["question_id"] for item in summary["question_results"]} == own_question_ids
    assert {item["answer_id"] for item in summary["question_results"]} == own_latest_answer_ids
    assert summary["follow_up_question_count"] == 1
    assert summary["follow_up_evaluation_count"] == 1
    assert summary["follow_up_results"][0]["parent_question_id"] == own_first_question_id


def test_identical_answer_text_is_not_reused_across_sessions(client):
    api, session_factory = client
    provider = FakeQuestionProvider()
    app.dependency_overrides[get_ai_provider] = lambda: provider
    with session_factory() as session:
        _, session_ids = add_candidate_and_sessions(session, session_count=2)
        questions = []
        for session_id in session_ids:
            question = QuestionAsked(
                session_id=session_id, question_text="How did you use Python in the Ledger API project?",
                expected_concepts=["Python"], difficulty="medium", category="Project", is_followup=False,
                supporting_facts=[
                    {"source": "resume", "section": "projects", "fact": "Ledger API: Built a FastAPI service with Python."},
                    {"source": "resume", "section": "skills", "fact": "Python"},
                ],
                grounding_type="resume_experience",
            )
            session.add(question)
            session.flush()
            questions.append(question.id)
        session.commit()

    answer_text = "I validated inputs before writing the response."
    first = api.post(f"/interview/{session_ids[0]}/answers", json={"question_id": questions[0], "answer": answer_text})
    second = api.post(f"/interview/{session_ids[1]}/answers", json={"question_id": questions[1], "answer": answer_text})

    assert first.status_code == second.status_code == 200
    assert first.json()["id"] != second.json()["id"]
    assert provider.evaluation_calls == 2
    assert [context["session_id"] for context in provider.evaluation_contexts] == session_ids
    assert [context["question_id"] for context in provider.evaluation_contexts] == questions


def test_question_grounding_rejects_unsupported_modalities_and_entities():
    profile = {
        "skills": ["Python", "machine learning"],
        "projects": ["HRV and facial thermography research at IIT Mandi"],
        "experience": [], "education": [], "domains": [],
    }
    response = response_for_count(5, profile)
    response["questions"][0]["question"] = (
        "During the HRV research at IIT Mandi, how did you align EEG and gaze data?"
    )
    response["questions"][0]["skill_tags"] = ["HRV"]
    response["questions"][0]["supporting_facts"] = [
        {"source": "resume", "section": "projects", "fact": profile["projects"][0]},
    ]

    with pytest.raises(HTTPException) as rejected:
        backend_main._validate_question_response(response, profile, 5)

    assert rejected.value.status_code == 502
    assert "unsupported" in rejected.value.detail.lower()


def test_question_grounding_accepts_extracted_resume_skills_and_alias_variants():
    profile = {
        "skills": ["python", "numpy", "css", "git", "html", "react", "fastapi"],
        "projects": [
            "Ledger API Portfolio: Built a FastAPI and ReactJS interface using HTML5 and CSS3, with Python and NumPy; changes tracked in GitHub."
        ],
        "experience": [], "education": [], "domains": [],
    }
    skill_variants = ["Python.", "NUMPY,", "CSS3", "GitHub", "HTML5", "React.js"]

    for skill_tag in skill_variants:
        response = response_for_count(5, profile)
        response["questions"][0].update({
            "question": "How did the Portfolio project organize its implementation?",
            "skill_tags": [skill_tag],
            "supporting_facts": [
                {"source": "resume", "section": "projects", "fact": profile["projects"][0]},
                {"source": "resume", "section": "skills", "fact": "react"},
            ],
        })
        backend_main._validate_question_response(response, profile, 5)


def test_skill_citation_alias_is_normalized_to_exact_extracted_profile_value():
    profile = {
        "skills": ["React", "Python", "FastAPI"],
        "projects": ["Ledger API Portfolio: Built a React and FastAPI interface with Python."],
        "experience": [], "education": [], "domains": [],
    }
    response = response_for_count(5, profile)
    response["questions"][1].update({
        "question": "Which React fundamentals matter when building reliable interfaces?",
        "skill_tags": ["ReactJS"],
        "supporting_facts": [{"source": "resume", "section": "skills", "fact": "React.js"}],
    })
    validated = backend_main._validate_question_response(response, profile, 5)
    assert validated[1]["supporting_facts"] == [
        {"source": "resume", "section": "skills", "fact": "React"},
    ]


def test_role_fit_citation_must_match_question_skill_tag():
    profile = {
        "skills": ["Python", "FastAPI"],
        "projects": ["Ledger API: Built a FastAPI service with Python."],
        "experience": [], "education": [], "domains": [],
    }
    response = response_for_count(5, profile, job_role="Python Developer")
    role_question = response["questions"][4]
    role_question["supporting_facts"] = [
        {"source": "resume", "section": "skills", "fact": "Python"},
        {"source": "job_role", "section": "job_role", "fact": "Python Developer"},
    ]
    with pytest.raises(HTTPException, match="resume skill matching"):
        backend_main._validate_question_response(response, profile, 5, job_role="Python Developer")


def test_resume_only_rejects_role_fit_even_when_resume_citations_exist():
    profile = {
        "skills": ["Python", "FastAPI"],
        "projects": ["Ledger API: Built a FastAPI service with Python."],
        "experience": [], "education": [], "domains": [],
    }
    response = response_for_count(5, profile)
    response["questions"][2].update({
        "question": "How do your FastAPI skills fit the role?",
        "category": "Technical",
        "skill_tags": ["FastAPI"],
        "supporting_facts": [
            {"source": "resume", "section": "skills", "fact": "FastAPI"},
        ],
        "grounding_type": "job_fit",
    })
    with pytest.raises(HTTPException, match="Resume-only interviews"):
        backend_main._validate_question_response(response, profile, 5)


def test_grounding_retry_feedback_is_sanitized_and_session_mode_specific():
    code = backend_main._grounding_failure_code(
        "Question 2 cited a fact that was not supplied in this session (source='job_description', "
        "section='job_description')."
    )
    feedback = backend_main._grounding_correction_feedback(
        code, has_job_role=True, has_job_description=False,
    )
    assert code == "invalid_citation_job_description_job_description"
    assert "no job_description is available to cite" in feedback
    assert "Python Developer" not in feedback


def test_expired_evaluation_lease_is_retryable_not_permanently_pending(monkeypatch):
    monkeypatch.setattr("app.main.settings.answer_evaluation_lease_seconds", 60)
    answer = Answer(
        question_id=1,
        transcript_text="synthetic answer",
        evaluation_status="evaluating",
        evaluation_started_at=datetime.now(timezone.utc) - timedelta(seconds=61),
    )
    assert backend_main._answer_evaluation_status(answer) == "unavailable"


def test_old_pending_attempt_does_not_block_completion_when_latest_answer_is_ready(client):
    api, session_factory = client
    with session_factory() as session:
        candidate_id, session_ids = add_candidate_and_sessions(session)
        session_id = session_ids[0]
        questions = [QuestionAsked(
            session_id=session_id,
            question_text=f"Synthetic primary question {index}?",
            expected_concepts=["Python"],
            difficulty="medium",
            category="Technical",
            is_followup=False,
        ) for index in range(5)]
        session.add_all(questions)
        session.flush()
        session.add(Answer(
            question_id=questions[0].id,
            transcript_text="earlier attempt",
            evaluation_status="evaluating",
            evaluation_started_at=datetime.now(timezone.utc),
        ))
        session.add(Answer(
            question_id=questions[0].id,
            transcript_text="latest attempt",
            evaluation_status="unavailable",
        ))
        session.add_all(Answer(
            question_id=question.id,
            transcript_text=f"answer {index}",
            evaluation_status="unavailable",
        ) for index, question in enumerate(questions[1:], start=1))
        session.commit()

    response = api.post(f"/interview/{session_id}/complete")
    assert response.status_code == 200, response.text
    report = api.get(f"/interview/{session_id}/report")
    assert report.status_code == 200
    assert report.json()["summary"]["primary_question_count"] == 5


def test_project_question_skill_tag_can_use_explicit_resume_skill_evidence():
    profile = {
        "skills": ["Python", "Pandas", "Machine Learning", "FastAPI"],
        "projects": [
            "Ledger API Student Performance Prediction: Built a prediction workflow using Python and Pandas. Trained a regression model and evaluated it with mean absolute error."
        ],
        "experience": [], "education": [], "domains": [],
    }
    response = response_for_count(5, profile)
    response["questions"][0].update({
        "question": "Walk through how the project evaluated its regression model.",
        "skill_tags": ["machine learning"],
        "supporting_facts": [
            {"source": "resume", "section": "projects", "fact": profile["projects"][0]},
        ],
    })

    validated = backend_main._validate_question_response(response, profile, 5)

    assert validated[0]["skill_tags"] == ["machine learning"]


def test_hypothetical_scenario_with_skill_citations_is_not_mislabeled_experience():
    profile = {
        "skills": ["Python", "NumPy", "FastAPI"],
        "projects": ["Ledger API: Built a FastAPI service with Python."],
        "experience": ["Built data preparation scripts for internal tools."], "education": [], "domains": [],
    }
    response = response_for_count(5, profile)
    response["questions"][2].update({
        "question": "If Python and NumPy produced unexpected values, how would you investigate?",
        "skill_tags": ["Python", "NumPy"],
        "supporting_facts": [
            {"source": "resume", "section": "experience", "fact": profile["experience"][0]},
            {"source": "resume", "section": "skills", "fact": "Python"},
            {"source": "resume", "section": "skills", "fact": "NumPy"},
        ],
        "grounding_type": "resume_experience",
    })

    validated = backend_main._validate_question_response(response, profile, 5)

    assert validated[2]["grounding_type"] == "general_technical"


def test_experience_claim_without_project_or_experience_citation_still_fails():
    profile = {
        "skills": ["Python", "NumPy", "FastAPI"],
        "projects": ["Ledger API: Built a FastAPI service with Python."],
        "experience": [], "education": [], "domains": [],
    }
    response = response_for_count(5, profile)
    response["questions"][2].update({
        "question": "During your experience, how did you use NumPy?",
        "skill_tags": ["NumPy"],
        "supporting_facts": [{"source": "resume", "section": "skills", "fact": "NumPy"}],
        "grounding_type": "resume_experience",
    })

    with pytest.raises(HTTPException, match="project or experience fact"):
        backend_main._validate_question_response(response, profile, 5)


def test_validator_adds_exact_same_candidate_fact_for_omitted_named_entity():
    profile = {
        "skills": ["Python", "FastAPI", "Git"],
        "projects": ["Ledger API: Built a FastAPI service with Python."],
        "experience": ["Built data preparation scripts for internal tools.", "Collaborated with a small engineering team using Git and PostgreSQL."],
        "education": [], "domains": [],
    }
    response = response_for_count(5, profile)
    response["questions"][2].update({
        "question": "Given your experience, how did you organize data scripts with Git?",
        "skill_tags": ["Git"],
        "supporting_facts": [{"source": "resume", "section": "experience", "fact": profile["experience"][0]}],
        "grounding_type": "resume_experience",
    })

    validated = backend_main._validate_question_response(response, profile, 5)

    assert {item["fact"] for item in validated[2]["supporting_facts"]} == set(profile["experience"])


def test_question_grounding_rejects_skill_not_in_resume_or_citations_with_diagnostic():
    profile = {
        "skills": ["Python", "NumPy", "CSS", "Git", "HTML", "React"],
        "projects": ["Portfolio: Built a web interface."],
        "experience": [], "education": [], "domains": [],
    }
    response = response_for_count(5, profile)
    response["questions"][0]["skill_tags"] = ["Alzheimer's imaging"]

    with pytest.raises(HTTPException) as rejected:
        backend_main._validate_question_response(response, profile, 5)

    assert rejected.value.status_code == 502
    assert "Alzheimer's imaging" in rejected.value.detail
    assert "extracted resume skills" in rejected.value.detail


def test_question_generation_regenerates_once_after_grounding_rejection(client):
    api, session_factory = client

    class CorrectingProvider(FakeQuestionProvider):
        def __init__(self):
            super().__init__()
            self.regeneration_feedback = None

        async def generate_questions(self, profile, *, job_role, job_description, count):
            response = response_for_count(count, profile, job_role=job_role, job_description=job_description)
            response["questions"][0]["skill_tags"] = ["Alzheimer's imaging"]
            return response

        async def regenerate_questions(self, profile, *, job_role, job_description, count, validation_feedback):
            self.regeneration_feedback = validation_feedback
            return GeneratedQuestions.model_validate(response_for_count(
                count, profile, job_role=job_role, job_description=job_description,
            ))

    provider = CorrectingProvider()
    app.dependency_overrides[get_ai_provider] = lambda: provider
    with session_factory() as session:
        candidate_id, session_ids = add_candidate_and_sessions(session)
        session.commit()

    response = api.post("/interview/generate", json={
        "candidate_id": candidate_id, "session_id": session_ids[0],
    })

    assert response.status_code == 200, response.text
    assert len(response.json()["questions"]) == 5
    assert "unsupported" in provider.regeneration_feedback.casefold()
    assert "Alzheimer's imaging" not in provider.regeneration_feedback


def test_question_generation_returns_actionable_error_after_bad_regeneration(client):
    api, session_factory = client

    class StillInvalidProvider(FakeQuestionProvider):
        async def generate_questions(self, profile, *, job_role, job_description, count):
            response = response_for_count(count, profile, job_role=job_role, job_description=job_description)
            response["questions"][0]["skill_tags"] = ["Alzheimer's imaging"]
            return response

        async def regenerate_questions(self, profile, *, job_role, job_description, count, validation_feedback):
            response = response_for_count(count, profile, job_role=job_role, job_description=job_description)
            response["questions"][0]["skill_tags"] = ["Alzheimer's imaging"]
            return response

    app.dependency_overrides[get_ai_provider] = StillInvalidProvider
    with session_factory() as session:
        candidate_id, session_ids = add_candidate_and_sessions(session)
        session.commit()

    response = api.post("/interview/generate", json={
        "candidate_id": candidate_id, "session_id": session_ids[0],
    })

    assert response.status_code == 502
    assert "after one correction" in response.json()["detail"]
    assert "not supported by this session's resume" in response.json()["detail"]
    assert "Alzheimer's imaging" not in response.json()["detail"]


@pytest.mark.parametrize("citation_update,expected_detail", [
    ([], "invalid question structure"),
    ([{"source": "resume", "section": "skills", "fact": "unprovided Kubernetes"}], "not supplied"),
])
def test_question_grounding_rejects_missing_or_invalid_skill_citations(citation_update, expected_detail):
    profile = {
        "skills": ["Python", "NumPy", "CSS", "Git", "HTML", "React"],
        "projects": ["Portfolio: Built a web interface with Python."],
        "experience": [], "education": [], "domains": [],
    }
    response = response_for_count(5, profile)
    response["questions"][0]["supporting_facts"] = citation_update

    with pytest.raises(HTTPException) as rejected:
        backend_main._validate_question_response(response, profile, 5)

    assert rejected.value.status_code == 502
    assert expected_detail in rejected.value.detail


def test_question_grounding_accepts_citation_that_joins_adjacent_parser_fragments():
    profile = {
        "skills": ["Python", "Pandas", "Machine Learning", "FastAPI"],
        "projects": [
            "Ledger API: Student Performance Prediction",
            "Built a prediction workflow using Python, Pandas and Scikit-learn. Cleaned student score data, trained a",
            "regression model and evaluated it with mean absolute error.",
        ],
        "experience": [], "education": [], "domains": [],
    }
    response = response_for_count(5, profile)
    response["questions"][0].update({
        "question": "Walk through how the project evaluated its regression model.",
        "skill_tags": ["machine learning"],
        "supporting_facts": [{
            "source": "resume", "section": "projects",
            "fact": "Ledger API: Student Performance Prediction: Built a prediction workflow using Python, Pandas and Scikit-learn. Cleaned student score data, trained a regression model and evaluated it with mean absolute error.",
        }],
    })

    validated = backend_main._validate_question_response(response, profile, 5)

    assert validated[0]["supporting_facts"][0]["fact"] == response["questions"][0]["supporting_facts"][0]["fact"]


def test_question_grounding_does_not_accept_new_words_in_joined_citation():
    profile = {
        "skills": ["Python", "Pandas", "FastAPI"],
        "projects": ["Student Performance Prediction", "Built a prediction workflow using Python and Pandas."],
        "experience": [], "education": [], "domains": [],
    }
    response = response_for_count(5, profile)
    response["questions"][0]["supporting_facts"] = [{
        "source": "resume", "section": "projects",
        "fact": "Student Performance Prediction used AWS: Built a prediction workflow using Python and Pandas.",
    }]

    with pytest.raises(HTTPException, match="not supplied"):
        backend_main._validate_question_response(response, profile, 5)


def test_identical_answer_retry_reuses_semantic_evaluation(client):
    api, session_factory = client
    provider = FakeQuestionProvider()
    app.dependency_overrides[get_ai_provider] = lambda: provider
    uploaded = api.post("/resume/upload", files={"file": ("synthetic.docx", docx_bytes(), "application/docx")})
    ids = uploaded.json()
    generated = api.post("/interview/generate", json={"candidate_id": ids["candidate_id"], "session_id": ids["session_id"]})
    question_id = generated.json()["questions"][0]["id"]
    body = {"question_id": question_id, "answer": "A semantically reasoned response."}
    first = api.post(f"/interview/{ids['session_id']}/answers", json=body)
    second = api.post(f"/interview/{ids['session_id']}/answers", json=body)
    assert first.json()["evaluation_status"] == "completed"
    assert second.json()["id"] == first.json()["id"]
    assert provider.evaluation_calls == 1
    with session_factory() as session:
        assert len(session.scalars(select(Answer)).all()) == 1
        assert len(session.scalars(select(QuestionAsked).where(QuestionAsked.is_followup.is_(True))).all()) == 1


def test_quota_failure_keeps_answer_and_same_answer_can_retry(client):
    api, session_factory = client
    provider = FakeQuestionProvider()
    provider.evaluation_failure = AIProviderQuotaExceeded("Gemini rate limit or quota was reached.")
    app.dependency_overrides[get_ai_provider] = lambda: provider
    uploaded = api.post("/resume/upload", files={"file": ("synthetic.docx", docx_bytes(), "application/docx")})
    ids = uploaded.json()
    generated = api.post("/interview/generate", json={"candidate_id": ids["candidate_id"], "session_id": ids["session_id"]})
    question_id = generated.json()["questions"][0]["id"]
    body = {"question_id": question_id, "answer": "A short answer that should remain saved."}
    first = api.post(f"/interview/{ids['session_id']}/answers", json=body)
    assert first.json()["evaluation_status"] == "unavailable"
    assert first.json()["evaluation"] is None
    with session_factory() as session:
        saved = session.scalar(select(Answer))
        assert saved.transcript_text == body["answer"]
        assert saved.evaluation_status == "unavailable"
    provider.evaluation_failure = None
    retried = api.post(f"/interview/{ids['session_id']}/answers", json=body)
    assert retried.json()["evaluation_status"] == "completed"
    assert retried.json()["id"] == first.json()["id"]
    with session_factory() as session:
        assert len(session.scalars(select(Answer)).all()) == 1


def test_unexpected_evaluator_error_is_safe_and_keeps_submitted_answer(client):
    api, session_factory = client
    provider = FakeQuestionProvider()
    provider.evaluation_failure = RuntimeError("sensitive evaluator details")
    app.dependency_overrides[get_ai_provider] = lambda: provider
    uploaded = api.post("/resume/upload", files={"file": ("synthetic.docx", docx_bytes(), "application/docx")})
    ids = uploaded.json()
    generated = api.post("/interview/generate", json={"candidate_id": ids["candidate_id"], "session_id": ids["session_id"]})
    answer_text = "A response that stays saved when evaluation fails."
    response = api.post(f"/interview/{ids['session_id']}/answers", json={
        "question_id": generated.json()["questions"][0]["id"], "answer": answer_text,
    })
    assert response.status_code == 200
    assert response.json()["evaluation"] is None
    assert response.json()["evaluation_status"] == "unavailable"
    assert "sensitive evaluator details" not in response.text
    with session_factory() as session:
        answer = session.scalar(select(Answer))
        assert answer.transcript_text == answer_text
        assert answer.evaluation_status == "unavailable"


def test_empty_answer_is_saved_with_explicit_zero_without_gemini_call(client):
    api, session_factory = client
    provider = FakeQuestionProvider()
    app.dependency_overrides[get_ai_provider] = lambda: provider
    uploaded = api.post("/resume/upload", files={"file": ("synthetic.docx", docx_bytes(), "application/docx")})
    ids = uploaded.json()
    generated = api.post("/interview/generate", json={"candidate_id": ids["candidate_id"], "session_id": ids["session_id"]})
    question_id = generated.json()["questions"][0]["id"]
    response = api.post(f"/interview/{ids['session_id']}/answers", json={"question_id": question_id, "answer": "   "})
    assert response.status_code == 200
    assert response.json()["evaluation"]["overall_score"] == 0
    assert "No answer was provided" in response.json()["evaluation"]["summary"]
    assert provider.evaluation_calls == 0
    with session_factory() as session:
        saved = session.scalar(select(Answer))
        assert saved is not None and saved.transcript_text == ""


def test_legacy_phrase_evaluation_is_preserved_when_semantic_evaluation_runs(client):
    api, session_factory = client
    provider = FakeQuestionProvider()
    app.dependency_overrides[get_ai_provider] = lambda: provider
    uploaded = api.post("/resume/upload", files={"file": ("synthetic.docx", docx_bytes(), "application/docx")})
    ids = uploaded.json()
    generated = api.post("/interview/generate", json={"candidate_id": ids["candidate_id"], "session_id": ids["session_id"]})
    question_id = generated.json()["questions"][0]["id"]
    with session_factory() as session:
        session.add(Answer(
            question_id=question_id,
            transcript_text="A previous answer.",
            evaluation_json={"evidence_coverage": 0.5, "matched_concepts": ["Python"]},
        ))
        session.commit()
    response = api.post(f"/interview/{ids['session_id']}/answers", json={
        "question_id": question_id, "answer": "A previous answer.",
    })
    assert response.json()["evaluation_status"] == "completed"
    with session_factory() as session:
        saved = session.scalar(select(Answer))
        assert saved.legacy_evaluation_json["evidence_coverage"] == 0.5
        assert saved.evaluation_json["overall_score"] == 7.5


def test_followup_answer_does_not_create_an_unbounded_followup_chain(client):
    api, session_factory = client
    provider = FakeQuestionProvider()
    app.dependency_overrides[get_ai_provider] = lambda: provider
    uploaded = api.post("/resume/upload", files={"file": ("synthetic.docx", docx_bytes(), "application/docx")})
    ids = uploaded.json()
    generated = api.post("/interview/generate", json={"candidate_id": ids["candidate_id"], "session_id": ids["session_id"]})
    primary_id = generated.json()["questions"][0]["id"]
    primary_answer = api.post(f"/interview/{ids['session_id']}/answers", json={"question_id": primary_id, "answer": "A detailed answer."})
    followup_id = primary_answer.json()["follow_up_question"]["id"]
    followup_answer = api.post(f"/interview/{ids['session_id']}/answers", json={"question_id": followup_id, "answer": "A detailed follow-up answer."})
    assert followup_answer.status_code == 200
    assert followup_answer.json()["follow_up_question"] is None
    second_primary_answer = api.post(
        f"/interview/{ids['session_id']}/answers",
        json={"question_id": primary_id, "answer": "A different answer to the primary question."},
    )
    assert second_primary_answer.status_code == 200
    assert second_primary_answer.json()["follow_up_question"] is None
    with session_factory() as session:
        followups = session.scalars(select(QuestionAsked).where(QuestionAsked.is_followup.is_(True))).all()
        assert len(followups) == 1
        assert followups[0].parent_question_id == primary_id


def test_upload_database_failure_removes_only_new_file(client):
    api, session_factory = client
    storage_dir = Path(backend_main.UPLOAD_DIR)

    def failing_db():
        session = session_factory()

        def fail_commit():
            raise SQLAlchemyError("synthetic database failure")

        session.commit = fail_commit
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = failing_db
    response = api.post("/resume/upload", files={"file": ("synthetic.docx", docx_bytes(), "application/docx")})
    assert response.status_code == 503
    assert list(storage_dir.iterdir()) == []
    with session_factory() as session:
        assert session.scalars(select(Candidate)).all() == []


@pytest.mark.parametrize("count", [2, 3, 6, 8, 11])
def test_invalid_question_counts_are_rejected(client, count):
    api, _ = client
    response = api.post("/interview/generate", json={"candidate_id": 1, "session_id": 1, "count": count})
    assert response.status_code == 422


@pytest.mark.parametrize("count", [5, 7, 10])
def test_supported_question_counts_are_persisted_exactly(client, count):
    api, session_factory = client
    provider = FakeQuestionProvider()
    app.dependency_overrides[get_ai_provider] = lambda: provider
    uploaded = api.post("/resume/upload", files={"file": ("synthetic.docx", docx_bytes(), "application/docx")})
    ids = uploaded.json()
    response = api.post("/interview/generate", json={
        "candidate_id": ids["candidate_id"], "session_id": ids["session_id"], "count": count,
    })
    assert response.status_code == 200, response.text
    assert len(response.json()["questions"]) == count
    with session_factory() as session:
        assert len(session.scalars(select(QuestionAsked)).all()) == count


def test_readiness_reports_current_migration_without_leaking_connection_details(client, monkeypatch):
    api, session_factory = client
    test_engine = session_factory.kw["bind"]
    monkeypatch.setattr(backend_main, "engine", test_engine)
    monkeypatch.setattr(backend_main.httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(backend_main.settings, "gemini_api_key", SecretStr("test-only-key"))
    with test_engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"
        ))
        connection.execute(text(
            "INSERT INTO alembic_version (version_num) VALUES ('0002_add_experience_details')"
        ))

    not_ready = api.get("/ready")
    assert not_ready.status_code == 503
    detail = not_ready.json()["detail"]
    assert detail["dependencies"]["database"] is True
    assert detail["dependencies"]["database_schema"] is False
    assert detail["optional_dependencies"]["ai_provider"] is True
    assert detail["diagnostics"] == ["database_migrations_required"]
    assert detail["migration_revision"] == "0002_add_experience_details"
    assert "password" not in not_ready.text.casefold()

    with test_engine.begin() as connection:
        connection.execute(text(
            "UPDATE alembic_version SET version_num='0006_user_accounts_ownership'"
        ))
    ready = api.get("/ready")
    assert ready.status_code == 200, ready.text
    assert ready.json()["status"] == "ok"
    assert ready.json()["optional_dependencies"]["confidence"] is True


def test_readiness_does_not_block_on_missing_gemini_key_or_optional_service(client, monkeypatch):
    api, session_factory = client
    test_engine = session_factory.kw["bind"]
    monkeypatch.setattr(backend_main, "engine", test_engine)
    monkeypatch.setattr(backend_main.settings, "gemini_api_key", None)
    class UnavailableOptionalServiceClient(FakeAsyncClient):
        async def get(self, url):
            raise httpx.ConnectError("synthetic optional-service outage")

    monkeypatch.setattr(backend_main.httpx, "AsyncClient", UnavailableOptionalServiceClient)
    with test_engine.begin() as connection:
        connection.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        connection.execute(text("INSERT INTO alembic_version VALUES ('0006_user_accounts_ownership')"))
    response = api.get("/ready")
    assert response.status_code == 200, response.text
    assert response.json()["dependencies"] == {"database": True, "database_schema": True}
    assert response.json()["optional_dependencies"]["ai_provider"] is False
    assert response.json()["optional_dependencies"]["confidence"] is False
    assert "gemini_api_key_not_configured" in response.json()["diagnostics"]


def test_malformed_llm_output_is_safe_and_not_persisted(client, monkeypatch):
    api, session_factory = client

    class MalformedProvider(FakeQuestionProvider):
        async def generate_questions(self, profile, *, job_role, job_description, count):
            return {"questions": [{"question": "private text"}]}

    app.dependency_overrides[get_ai_provider] = MalformedProvider
    uploaded = api.post("/resume/upload", files={"file": ("synthetic.docx", docx_bytes(), "application/docx")})
    ids = uploaded.json()
    generated = api.post("/interview/generate", json={"candidate_id": ids["candidate_id"], "session_id": ids["session_id"]})
    assert generated.status_code == 502
    assert "private text" not in generated.text
    with session_factory() as session:
        assert session.scalars(select(QuestionAsked)).all() == []


def test_quota_error_is_safe_and_not_persisted(client):
    api, session_factory = client
    app.dependency_overrides[get_ai_provider] = lambda: FakeQuestionProvider(
        AIProviderQuotaExceeded("Gemini rate limit or quota was reached.")
    )
    uploaded = api.post("/resume/upload", files={"file": ("synthetic.docx", docx_bytes(), "application/docx")})
    ids = uploaded.json()
    response = api.post("/interview/generate", json={"candidate_id": ids["candidate_id"], "session_id": ids["session_id"]})
    assert response.status_code == 429
    with session_factory() as session:
        assert session.scalars(select(QuestionAsked)).all() == []


def test_incomplete_question_set_for_requested_count_is_not_persisted(client):
    api, session_factory = client

    class IncompleteProvider(FakeQuestionProvider):
        async def generate_questions(self, profile, *, job_role, job_description, count):
            return GeneratedQuestions.model_validate(response_for_count(5))

    app.dependency_overrides[get_ai_provider] = IncompleteProvider
    uploaded = api.post("/resume/upload", files={"file": ("synthetic.docx", docx_bytes(), "application/docx")})
    ids = uploaded.json()
    response = api.post("/interview/generate", json={
        "candidate_id": ids["candidate_id"], "session_id": ids["session_id"], "count": 7,
    })
    assert response.status_code == 502
    assert "incomplete" in response.json()["detail"]
    with session_factory() as session:
        assert session.scalars(select(QuestionAsked)).all() == []


def test_final_primary_question_without_followup_can_complete_and_open_report(client):
    api, session_factory = client
    session_id = create_interview_for_completion(api, session_factory)

    completed = api.post(f"/interview/{session_id}/complete")

    assert completed.status_code == 200, completed.text
    assert completed.json()["overall_score"] == 7.5
    assert completed.json()["summary"]["primary_question_count"] == 5
    assert completed.json()["summary"]["follow_up_question_count"] == 0
    assert api.get(f"/interview/{session_id}").json()["status"] == "completed"
    assert api.get(f"/interview/{session_id}/report").status_code == 200
    with session_factory() as session:
        assert session.scalar(select(InterviewSession).where(InterviewSession.id == session_id)).status == "completed"
        assert len(session.scalars(select(FinalReport).where(FinalReport.session_id == session_id)).all()) == 1


def test_unanswered_optional_followup_can_be_skipped_and_does_not_block_completion(client):
    api, session_factory = client
    session_id = create_interview_for_completion(api, session_factory, followup=True)

    completed = api.post(f"/interview/{session_id}/complete")

    assert completed.status_code == 200, completed.text
    assert completed.json()["summary"]["primary_question_count"] == 5
    assert completed.json()["summary"]["follow_up_question_count"] == 1
    assert completed.json()["summary"]["follow_up_answer_count"] == 0


def test_answered_optional_followup_is_preserved_but_not_counted_as_primary(client):
    api, session_factory = client
    session_id = create_interview_for_completion(api, session_factory, followup=True, followup_answer=True)

    completed = api.post(f"/interview/{session_id}/complete")

    assert completed.status_code == 200, completed.text
    assert completed.json()["summary"]["primary_question_count"] == 5
    assert completed.json()["summary"]["follow_up_answer_count"] == 1
    session = api.get(f"/interview/{session_id}").json()
    followups = [question for question in session["questions"] if question["is_followup"]]
    assert len(followups) == 1
    assert followups[0]["answers"][0]["answer"] == "Follow-up answer"


def test_completion_rejects_missing_primary_answer_without_completing(client):
    api, session_factory = client
    session_id = create_interview_for_completion(api, session_factory, answered_count=4)

    completed = api.post(f"/interview/{session_id}/complete")

    assert completed.status_code == 409
    assert api.get(f"/interview/{session_id}").json()["status"] == "active"
    assert api.get(f"/interview/{session_id}/report").status_code == 409
    with session_factory() as session:
        assert session.scalar(select(FinalReport).where(FinalReport.session_id == session_id)) is None


def test_duplicate_completion_is_idempotent_and_refresh_can_retrieve_report(client):
    api, session_factory = client
    session_id = create_interview_for_completion(api, session_factory)

    first = api.post(f"/interview/{session_id}/complete")
    second = api.post(f"/interview/{session_id}/complete")

    assert first.status_code == second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    refreshed_session = api.get(f"/interview/{session_id}")
    refreshed_report = api.get(f"/interview/{session_id}/report")
    assert refreshed_session.status_code == refreshed_report.status_code == 200
    assert refreshed_session.json()["status"] == "completed"
    assert refreshed_report.json()["id"] == first.json()["id"]
    with session_factory() as session:
        assert len(session.scalars(select(FinalReport).where(FinalReport.session_id == session_id)).all()) == 1


def test_pending_answer_evaluation_blocks_completion_until_submission_finishes(client):
    api, session_factory = client
    session_id = create_interview_for_completion(api, session_factory, pending=True)

    completed = api.post(f"/interview/{session_id}/complete")

    assert completed.status_code == 409
    assert "pending" in completed.json()["detail"].lower()
    refreshed = api.get(f"/interview/{session_id}").json()
    assert refreshed["status"] == "active"
    assert refreshed["questions"][0]["answers"][0]["evaluation_status"] == "in_progress"

