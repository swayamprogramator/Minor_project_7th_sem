"""Authentication, ownership, resume management, and history API tests."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import pytest
from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import Candidate, InterviewSession
from app.services.auth import verify_password


@pytest.fixture
def api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.main.UPLOAD_DIR", tmp_path / "uploads")
    with TestClient(app) as client:
        yield client, factory
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
    engine.dispose()


def csrf(client: TestClient) -> str:
    response = client.get("/auth/csrf")
    assert response.status_code == 200
    return response.json()["csrf_token"]


def register(client: TestClient, email: str, name: str = "Synthetic Candidate") -> str:
    token = csrf(client)
    response = client.post("/auth/register", headers={"X-CSRF-Token": token}, json={
        "email": email,
        "full_name": name,
        "password": "synthetic-test-password-123",
    })
    assert response.status_code == 200, response.text
    assert response.json()["user"]["email"] == email.casefold()
    assert client.cookies.get("resume_session")
    assert client.cookies.get("resume_csrf")
    return response.json()["csrf_token"]


def resume_docx() -> bytes:
    document = Document()
    for line in [
        "Alex Morgan",
        "Skills:",
        "Python, NumPy, React, HTML, CSS, Git",
        "Projects:",
        "Student Planner: Built a Python and React application.",
        "Education:",
        "Bachelor of Computer Science",
    ]:
        document.add_paragraph(line)
    stream = BytesIO()
    document.save(stream)
    return stream.getvalue()


def upload(client: TestClient) -> dict:
    response = client.post("/resume/upload", files={
        "file": ("synthetic.docx", resume_docx(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    }, headers={"X-CSRF-Token": client.cookies.get("resume_csrf", "")})
    assert response.status_code == 200, response.text
    return response.json()


def test_registration_password_hash_current_user_and_logout_revocation(api):
    client, factory = api
    assert client.get("/auth/me").status_code == 401
    token = register(client, "Candidate@example.test", "Alex Morgan")
    assert client.get("/auth/me").json()["full_name"] == "Alex Morgan"
    with factory() as db:
        from app.models import User
        user = db.query(User).one()
        assert user.password_hash != "synthetic-test-password-123"
        assert verify_password("synthetic-test-password-123", user.password_hash)
    logout = client.post("/auth/logout", headers={"X-CSRF-Token": token})
    assert logout.status_code == 200
    assert client.get("/auth/me").status_code == 401
    fresh_csrf = csrf(client)
    bad = client.post("/auth/login", headers={"X-CSRF-Token": fresh_csrf}, json={
        "email": "candidate@example.test", "password": "incorrect-password",
    })
    assert bad.status_code == 401
    login = client.post("/auth/login", headers={"X-CSRF-Token": fresh_csrf}, json={
        "email": "CANDIDATE@example.test", "password": "synthetic-test-password-123",
    })
    assert login.status_code == 200
    assert client.get("/auth/me").status_code == 200


def test_csrf_and_protected_routes_reject_anonymous_requests(api):
    client, _ = api
    no_token = client.post("/auth/register", json={
        "email": "nobody@example.test", "full_name": "Nobody", "password": "synthetic-test-password-123",
    })
    assert no_token.status_code == 403
    assert client.get("/resumes").status_code == 401
    assert client.get("/interviews").status_code == 401
    assert client.post("/interview/1/complete").status_code == 401


def test_resume_edit_download_and_session_creation_are_owner_scoped(api):
    client, _ = api
    token = register(client, "owner@example.test")
    uploaded = upload(client)
    candidate_id = uploaded["candidate_id"]
    edited = client.put(f"/resumes/{candidate_id}", headers={"X-CSRF-Token": token}, json={
        "name": "Alex Morgan",
        "email": "alex@example.test",
        "phone": "+1 555 0100",
        "skills": ["Python", "NumPy", "React", "HTML", "CSS", "Git", "PostgreSQL"],
        "experience_years": 2,
        "experience": ["Research intern at a fictional lab"],
        "education": ["Bachelor of Computer Science, Fictional University, 2026"],
        "projects": ["Student Planner: Built a Python and React application."],
        "domain_tags": ["web development", "data analysis"],
    })
    assert edited.status_code == 200, edited.text
    assert "PostgreSQL" in edited.json()["skills"]
    assert "skills" in edited.json()["edited_fields"]
    assert "NumPy" not in edited.json()["extracted"]["skills"] or "PostgreSQL" not in edited.json()["extracted"]["skills"]
    assert client.get(f"/resumes/{candidate_id}/file").status_code == 200
    new_session = client.post(f"/resumes/{candidate_id}/sessions", headers={"X-CSRF-Token": token})
    assert new_session.status_code == 200
    history = client.get("/interviews?page=1&page_size=1")
    assert history.status_code == 200
    assert history.json()["total"] == 2
    assert len(history.json()["items"]) == 1
    assert client.get("/dashboard").json()["summary"]["resume_count"] == 1


def test_cross_account_and_unclaimed_legacy_records_are_private(api):
    client, factory = api
    first_csrf = register(client, "first@example.test", "First User")
    uploaded = upload(client)
    session_id = uploaded["session_id"]
    candidate_id = uploaded["candidate_id"]
    client.post("/auth/logout", headers={"X-CSRF-Token": first_csrf})
    second_csrf = register(client, "second@example.test", "Second User")
    assert client.get(f"/resumes/{candidate_id}").status_code == 404
    assert client.get(f"/resumes/{candidate_id}/file").status_code == 404
    assert client.get(f"/interview/{session_id}").status_code == 404
    assert client.get(f"/interview/{session_id}/report").status_code == 404
    assert client.post(f"/interview/{session_id}/complete", headers={"X-CSRF-Token": second_csrf}).status_code == 404
    with factory() as db:
        legacy = Candidate(name="Unclaimed Legacy", resume_file_path=None)
        db.add(legacy)
        db.flush()
        legacy_session = InterviewSession(candidate_id=legacy.id, status="active")
        db.add(legacy_session)
        db.commit()
        legacy_session_id = legacy_session.id
    assert client.get(f"/interview/{legacy_session_id}").status_code == 404
    assert client.get("/resumes").json()["total"] == 0


def test_duplicate_registration_has_generic_error(api):
    client, _ = api
    register(client, "same@example.test")
    client.post("/auth/logout", headers={"X-CSRF-Token": client.cookies.get("resume_csrf")})
    token = csrf(client)
    duplicate = client.post("/auth/register", headers={"X-CSRF-Token": token}, json={
        "email": "same@example.test", "full_name": "Another", "password": "synthetic-test-password-123",
    })
    assert duplicate.status_code == 409
    assert "already" not in duplicate.text.casefold()
