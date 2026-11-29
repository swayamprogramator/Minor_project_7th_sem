"""FastAPI application entry point for the interview orchestration backend."""

import os
import tempfile
import re
import httpx
from pathlib import Path

from fastapi import FastAPI
from fastapi import File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy.orm import Session
from fastapi import Depends

from app.db.session import SessionLocal
from app.models import Candidate, ResumeProfile, InterviewSession, QuestionAsked
from app.services.resume_parser import parse_resume

app = FastAPI(
    title="Resume Interview Backend",
    version="0.1.0",
    description="Backend API for the personalized interview platform.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
    ],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


class ResumeUploadResponse(BaseModel):
    """Structured profile returned after parsing an uploaded resume."""

    filename: str
    skills: list[str]
    experience_years: float | None
    experience: list[str]
    projects: list[str]
    domain_tags: list[str]
    candidate_id: int
    session_id: int


@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    """Report whether the backend process is running."""
    return {"status": "ok", "service": "backend"}


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@app.post("/resume/upload", response_model=ResumeUploadResponse, tags=["resume"])
async def upload_resume(
    file: UploadFile = File(...), db: Session = Depends(get_db)
) -> ResumeUploadResponse:
    """Parse an uploaded resume and persist candidate/profile/session records."""
    suffix = Path(file.filename or "").suffix.casefold()
    if suffix not in {".pdf", ".docx"}:
        raise HTTPException(status_code=400, detail="Only PDF and DOCX resumes are supported.")

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="The uploaded resume is empty.")

    temporary_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temporary_file:
            temporary_file.write(content)
            temporary_path = temporary_file.name
        profile = parse_resume(temporary_path)
    except (ValueError, OSError, RuntimeError) as error:
        raise HTTPException(status_code=422, detail=f"Could not parse the resume: {error}") from error
    finally:
        if temporary_path:
            try:
                os.unlink(temporary_path)
            except OSError:
                pass

    # Keep the uploaded file in the mounted uploads directory.
    upload_dir = Path("/app/uploads")
    upload_dir.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(file.filename or "resume").name)
    stored_path = upload_dir / safe_name
    stored_path.write_bytes(content)

    candidate_name = Path(file.filename or "Candidate").stem.replace("_", " ").replace("-", " ").strip() or "Candidate"
    candidate = Candidate(name=candidate_name, resume_file_path=str(stored_path))
    db.add(candidate)
    db.flush()
    profile_data = profile.to_dict()
    resume_profile = ResumeProfile(
        candidate_id=candidate.id,
        skills=profile_data.get("skills", []),
        experience_years=profile_data.get("experience_years"),
        experience=profile_data.get("experience", []),
        projects=profile_data.get("projects", []),
        domain_tags=profile_data.get("domain_tags", []),
    )
    db.add(resume_profile)
    session = InterviewSession(candidate_id=candidate.id, status="active")
    db.add(session)
    db.commit()
    db.refresh(candidate)
    db.refresh(session)

    return ResumeUploadResponse(
        filename=file.filename or "resume",
        candidate_id=candidate.id,
        session_id=session.id,
        **profile_data,
    )


class GenerateQuestionsRequest(BaseModel):
    candidate_id: int
    session_id: int
    count: int = 5


@app.post("/interview/generate", tags=["interview"])
async def generate_interview_questions(
    request: GenerateQuestionsRequest, db: Session = Depends(get_db)
):
    """Generate questions via the local LLM service and persist them."""
    candidate = db.get(Candidate, request.candidate_id)
    session = db.get(InterviewSession, request.session_id)
    profile = db.query(ResumeProfile).filter_by(candidate_id=request.candidate_id).first()
    if not candidate or not session or not profile or session.candidate_id != candidate.id:
        raise HTTPException(status_code=404, detail="Candidate, profile, or interview session not found.")
    payload = {
        "skills": profile.skills or [],
        "projects": profile.projects or [],
        "experience": profile.experience or [],
        "domains": profile.domain_tags or [],
        "count": max(1, min(request.count, 10)),
    }
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(f"{os.getenv('LLM_SERVICE_URL', 'http://llm-service:8001')}/generate-questions", json=payload)
            response.raise_for_status()
            generated = response.json().get("questions", [])
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Local LLM service failed: {error}") from error

    saved = []
    for item in generated:
        question = QuestionAsked(
            session_id=session.id,
            question_text=item["question"],
            expected_concepts=item.get("expected_concepts", []),
            difficulty=item.get("difficulty", "medium"),
            is_followup=False,
        )
        db.add(question)
        saved.append(question)
    db.commit()
    for question in saved:
        db.refresh(question)
    return {"candidate_id": candidate.id, "session_id": session.id,
            "questions": [{"id": q.id, "question": q.question_text, "difficulty": q.difficulty} for q in saved]}
