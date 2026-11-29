"""FastAPI application for resume intake and interview orchestration."""

from __future__ import annotations

import logging
import re
import uuid
import zipfile
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Literal

import httpx
from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import SessionLocal, engine, get_db
from app.models import Answer, Candidate, FinalReport, InterviewSession, QuestionAsked, ResumeProfile, User
from app.services.ai import get_ai_provider
from app.services.ai.base import (
    AIInvalidResponse,
    AIModelUnavailable,
    AIProvider,
    AIProviderError,
    AIProviderNotConfigured,
    AIProviderQuotaExceeded,
    AIProviderTimeout,
)
from app.services.ai.schemas import (
    AnswerEvaluation,
    GeneratedQuestions,
    QUESTION_CATEGORIES,
    QuestionCategory,
    category_distribution,
    questions_are_near_duplicate,
)
from app.services.resume_parser import match_skills, normalize_skill, parse_resume
from app.services.auth import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    clear_auth_cookies,
    create_login_session,
    DUMMY_PASSWORD_HASH,
    get_current_user,
    hash_password,
    issue_csrf,
    revoke_login_session,
    valid_email,
    validate_csrf,
    verify_password,
)

logger = logging.getLogger(__name__)
UPLOAD_DIR = Path(settings.upload_dir)
ALLOWED_SUFFIXES = {".pdf", ".docx"}

app = FastAPI(
    title="Resume Interview Backend",
    version="0.2.0",
    description="Backend API for the personalized interview platform.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.app_origin],
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["Content-Type", "X-CSRF-Token"],
    allow_credentials=True,
)


@app.middleware("http")
async def csrf_guard(request: Request, call_next):
    """Require a same-origin double-submit token for authenticated mutations."""
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and (
        request.cookies.get(SESSION_COOKIE)
        or request.url.path in {"/auth/register", "/auth/login"}
    ):
        try:
            validate_csrf(request, request.headers.get("x-csrf-token"))
        except HTTPException as error:
            return JSONResponse(status_code=error.status_code, content={"detail": error.detail})
    return await call_next(request)


class ResumeUploadResponse(BaseModel):
    filename: str
    candidate_name: str | None
    skills: list[str]
    experience_years: float | None
    experience: list[str]
    projects: list[str]
    education: list[str]
    domain_tags: list[str]
    candidate_id: int
    session_id: int


class GenerateQuestionsRequest(BaseModel):
    candidate_id: int = Field(gt=0)
    session_id: int = Field(gt=0)
    count: Literal[5, 7, 10] = 5
    job_role: str | None = Field(default=None, max_length=100)
    job_description: str | None = Field(default=None, max_length=8000)

    @field_validator("job_role")
    @classmethod
    def validate_job_role(cls, value: str | None) -> str | None:
        return value.strip() if value and value.strip() else None

    @field_validator("job_description")
    @classmethod
    def validate_job_description(cls, value: str | None) -> str | None:
        return value.strip() if value and value.strip() else None


class QuestionOutput(BaseModel):
    id: int
    question: str
    category: QuestionCategory
    difficulty: Literal["easy", "medium", "hard"]
    expected_concepts: list[str]
    skill_tags: list[str]
    supporting_facts: list[dict[str, str]]
    grounding_type: Literal["resume_experience", "general_technical", "job_fit", "legacy"]


class GenerateQuestionsResponse(BaseModel):
    candidate_id: int
    session_id: int
    generator: str
    questions: list[QuestionOutput] = Field(min_length=5, max_length=10)


class AnswerSubmission(BaseModel):
    question_id: int = Field(gt=0)
    answer: str = Field(max_length=10000)

    @field_validator("answer")
    @classmethod
    def normalize_answer(cls, value: str) -> str:
        return value.strip()


class AnswerOutput(BaseModel):
    id: int
    question_id: int
    evaluation: dict | None
    evaluation_status: Literal["completed", "unavailable", "in_progress"]
    message: str | None = None
    follow_up_question: dict[str, object] | None = None


class RegistrationRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=12, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return valid_email(value)

    @field_validator("full_name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Enter your name.")
        return value


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return valid_email(value)


class AccountProfileUpdate(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)

    @field_validator("full_name")
    @classmethod
    def clean_full_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Name cannot be empty.")
        return normalized


class ResumeProfileUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=40)
    skills: list[str] = Field(max_length=100)
    experience_years: float | None = Field(default=None, ge=0, le=80)
    experience: list[str] = Field(max_length=40)
    education: list[str] = Field(max_length=40)
    projects: list[str] = Field(max_length=40)
    domain_tags: list[str] = Field(max_length=40)

    @field_validator("name")
    @classmethod
    def nonempty_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Name cannot be empty.")
        return value.strip()

    @field_validator("email")
    @classmethod
    def normalize_optional_email(cls, value: str | None) -> str | None:
        return valid_email(value) if value and value.strip() else None

    @field_validator("phone")
    @classmethod
    def normalize_optional_phone(cls, value: str | None) -> str | None:
        normalized = value.strip() if value and value.strip() else None
        if normalized and not re.fullmatch(r"[+()\d.\-\s]{5,40}", normalized):
            raise ValueError("Enter a valid phone number.")
        return normalized

    @field_validator("skills", "experience", "education", "projects", "domain_tags")
    @classmethod
    def clean_list_fields(cls, values: list[str]) -> list[str]:
        cleaned = [item.strip() for item in values if item and item.strip()]
        if any(len(item) > 1500 for item in cleaned):
            raise ValueError("Profile entries must be 1,500 characters or fewer.")
        return list(dict.fromkeys(cleaned))


def _user_response(user: User) -> dict[str, object]:
    return {"id": user.id, "email": user.email, "full_name": user.full_name}


@app.get("/auth/csrf", tags=["authentication"])
def get_csrf_token(request: Request, response: Response) -> dict[str, str]:
    """Issue a same-site double-submit CSRF token before login or registration."""
    return {"csrf_token": issue_csrf(response, request.cookies.get(CSRF_COOKIE))}


@app.post("/auth/register", tags=["authentication"])
def register(
    request: RegistrationRequest,
    response: Response,
    db: Session = Depends(get_db),
    _: None = Depends(validate_csrf),
) -> dict[str, object]:
    if db.scalar(select(User.id).where(User.email == request.email)):
        raise HTTPException(status_code=409, detail="Unable to create an account with these details.")
    user = User(
        email=request.email,
        full_name=request.full_name,
        password_hash=hash_password(request.password),
    )
    db.add(user)
    try:
        db.flush()
        create_login_session(db, response, user)
        db.commit()
        db.refresh(user)
    except SQLAlchemyError as error:
        db.rollback()
        logger.warning("Account creation failed (%s)", type(error).__name__)
        raise HTTPException(status_code=409, detail="Unable to create an account with these details.") from error
    csrf_token = issue_csrf(response)
    return {"user": _user_response(user), "csrf_token": csrf_token}


@app.post("/auth/login", tags=["authentication"])
def login(
    request: LoginRequest,
    response: Response,
    db: Session = Depends(get_db),
    _: None = Depends(validate_csrf),
) -> dict[str, object]:
    user = db.scalar(select(User).where(User.email == request.email))
    password_matches = verify_password(request.password, user.password_hash if user else DUMMY_PASSWORD_HASH)
    if not user or not password_matches:
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")
    create_login_session(db, response, user)
    db.commit()
    csrf_token = issue_csrf(response)
    return {"user": _user_response(user), "csrf_token": csrf_token}


@app.post("/auth/logout", tags=["authentication"])
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
    __: None = Depends(validate_csrf),
) -> dict[str, str]:
    revoke_login_session(db, request)
    db.commit()
    clear_auth_cookies(response)
    return {"status": "ok"}


@app.get("/auth/me", tags=["authentication"])
def current_user(user: User = Depends(get_current_user)) -> dict[str, object]:
    return _user_response(user)


@app.put("/auth/me", tags=["authentication"])
def update_current_user(
    request: AccountProfileUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, object]:
    user.full_name = request.full_name
    db.commit()
    db.refresh(user)
    return _user_response(user)


def _owned_candidate(db: Session, user: User, candidate_id: int) -> tuple[Candidate, ResumeProfile]:
    candidate = db.scalar(select(Candidate).where(
        Candidate.id == candidate_id,
        Candidate.owner_user_id == user.id,
    ))
    if not candidate:
        raise HTTPException(status_code=404, detail="Resume not found.")
    profile = db.scalar(select(ResumeProfile).where(ResumeProfile.candidate_id == candidate.id))
    if not profile:
        raise HTTPException(status_code=404, detail="Resume profile not found.")
    return candidate, profile


def _owned_session(db: Session, user: User, session_id: int) -> InterviewSession:
    interview = db.scalar(
        select(InterviewSession)
        .join(Candidate, Candidate.id == InterviewSession.candidate_id)
        .where(InterviewSession.id == session_id, Candidate.owner_user_id == user.id)
    )
    if not interview:
        raise HTTPException(status_code=404, detail="Interview session not found.")
    return interview


def _resume_payload(candidate: Candidate, profile: ResumeProfile) -> dict[str, object]:
    current = {
        "name": candidate.name,
        "email": candidate.email,
        "phone": candidate.phone,
        "skills": profile.skills or [],
        "experience_years": profile.experience_years,
        "experience": profile.experience or [],
        "education": profile.education or [],
        "projects": profile.projects or [],
        "domain_tags": profile.domain_tags or [],
    }
    extracted = profile.extracted_data or {
        "candidate_name": candidate.name,
        **{key: value for key, value in current.items() if key not in {"name", "email", "phone"}},
    }
    return {
        "candidate_id": candidate.id,
        "filename": candidate.resume_filename or (Path(candidate.resume_file_path).name if candidate.resume_file_path else None),
        "created_at": candidate.created_at.isoformat() if candidate.created_at else None,
        **current,
        "extracted": extracted,
        "edited_fields": profile.edited_fields or [],
    }


@app.get("/dashboard", tags=["dashboard"])
def candidate_dashboard(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, object]:
    resume_count = db.scalar(select(func.count(Candidate.id)).where(Candidate.owner_user_id == user.id)) or 0
    session_query = select(InterviewSession).join(Candidate).where(Candidate.owner_user_id == user.id)
    sessions = db.scalars(session_query.order_by(InterviewSession.started_at.desc()).limit(5)).all()
    total_sessions = db.scalar(select(func.count()).select_from(InterviewSession).join(Candidate).where(Candidate.owner_user_id == user.id)) or 0
    completed_sessions = db.scalar(select(func.count()).select_from(InterviewSession).join(Candidate).where(
        Candidate.owner_user_id == user.id, InterviewSession.status == "completed",
    )) or 0
    average_score = db.scalar(select(func.avg(FinalReport.overall_score)).join(
        InterviewSession, InterviewSession.id == FinalReport.session_id,
    ).join(Candidate, Candidate.id == InterviewSession.candidate_id).where(
        Candidate.owner_user_id == user.id, FinalReport.overall_score.is_not(None),
    ))
    recent = []
    for interview in sessions:
        candidate, profile = _owned_candidate(db, user, interview.candidate_id)
        report = db.scalar(select(FinalReport).where(FinalReport.session_id == interview.id))
        recent.append({
            "session_id": interview.id,
            "resume_name": candidate.resume_filename or "Resume",
            "job_role": interview.job_role,
            "status": interview.status,
            "started_at": interview.started_at.isoformat() if interview.started_at else None,
            "ended_at": interview.ended_at.isoformat() if interview.ended_at else None,
            "overall_score": report.overall_score if report else None,
            "report_available": report is not None,
            "profile_name": candidate.name,
            "candidate_id": candidate.id,
            "question_count": db.scalar(select(func.count(QuestionAsked.id)).where(
                QuestionAsked.session_id == interview.id, QuestionAsked.is_followup.is_(False),
            )) or 0,
        })
    return {
        "user": _user_response(user),
        "summary": {
            "resume_count": resume_count,
            "interview_count": total_sessions,
            "completed_interview_count": completed_sessions,
            "average_score": round(float(average_score), 1) if average_score is not None else None,
        },
        "recent_interviews": recent,
    }


@app.get("/resumes", tags=["resumes"])
def list_resumes(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict[str, object]:
    candidates = db.scalars(select(Candidate).where(
        Candidate.owner_user_id == user.id,
    ).order_by(Candidate.created_at.desc(), Candidate.id.desc())).all()
    items = []
    for candidate in candidates:
        profile = db.scalar(select(ResumeProfile).where(ResumeProfile.candidate_id == candidate.id))
        if profile:
            items.append(_resume_payload(candidate, profile))
    return {"items": items, "total": len(items)}


@app.get("/resumes/{candidate_id}", tags=["resumes"])
def get_resume(candidate_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict[str, object]:
    candidate, profile = _owned_candidate(db, user, candidate_id)
    return _resume_payload(candidate, profile)


@app.put("/resumes/{candidate_id}", tags=["resumes"])
def update_resume(
    candidate_id: int,
    request: ResumeProfileUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, object]:
    candidate, profile = _owned_candidate(db, user, candidate_id)
    if profile.extracted_data is None:
        profile.extracted_data = {
            "candidate_name": candidate.name,
            "skills": profile.skills or [],
            "experience_years": profile.experience_years,
            "experience": profile.experience or [],
            "education": profile.education or [],
            "projects": profile.projects or [],
            "domain_tags": profile.domain_tags or [],
        }
    updated = request.model_dump()
    candidate.name = updated.pop("name")
    candidate.email = updated.pop("email")
    candidate.phone = updated.pop("phone")
    for key, value in updated.items():
        setattr(profile, key, value)
    extracted = profile.extracted_data
    edited_fields = []
    for key, value in {
        "name": candidate.name,
        "email": candidate.email,
        "phone": candidate.phone,
        **updated,
    }.items():
        source_key = "candidate_name" if key == "name" else key
        source_value = extracted.get(source_key)
        if value != source_value:
            edited_fields.append(key)
    profile.edited_fields = edited_fields
    try:
        db.commit()
        db.refresh(profile)
    except SQLAlchemyError as error:
        db.rollback()
        logger.error("Resume profile update failed (%s)", type(error).__name__)
        raise HTTPException(status_code=503, detail="Resume profile could not be updated.") from error
    return _resume_payload(candidate, profile)


@app.get("/resumes/{candidate_id}/file", tags=["resumes"])
def download_resume(candidate_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> FileResponse:
    candidate, _ = _owned_candidate(db, user, candidate_id)
    if not candidate.resume_file_path:
        raise HTTPException(status_code=404, detail="Resume file is unavailable.")
    root = UPLOAD_DIR.resolve()
    path = Path(candidate.resume_file_path).resolve()
    if path.parent != root or not path.is_file():
        raise HTTPException(status_code=404, detail="Resume file is unavailable.")
    return FileResponse(path, filename=path.name, media_type="application/pdf" if path.suffix.casefold() == ".pdf" else "application/vnd.openxmlformats-officedocument.wordprocessingml.document")


@app.post("/resumes/{candidate_id}/sessions", tags=["resumes", "interview"])
def create_resume_session(
    candidate_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, int | str]:
    candidate, _ = _owned_candidate(db, user, candidate_id)
    interview = InterviewSession(candidate_id=candidate.id, status="active")
    db.add(interview)
    try:
        db.commit()
        db.refresh(interview)
    except SQLAlchemyError as error:
        db.rollback()
        raise HTTPException(status_code=503, detail="Interview session could not be created.") from error
    return {"candidate_id": candidate.id, "session_id": interview.id, "status": interview.status}


@app.get("/interviews", tags=["interviews"])
def list_interviews(
    status: Literal["all", "active", "completed"] = "all",
    sort: Literal["newest", "oldest"] = "newest",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, object]:
    statement = select(InterviewSession).join(Candidate).where(Candidate.owner_user_id == user.id)
    if status != "all":
        statement = statement.where(InterviewSession.status == status)
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    ordering = InterviewSession.started_at.asc() if sort == "oldest" else InterviewSession.started_at.desc()
    sessions = db.scalars(statement.order_by(ordering, InterviewSession.id.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    items = []
    for interview in sessions:
        candidate, _ = _owned_candidate(db, user, interview.candidate_id)
        report = db.scalar(select(FinalReport).where(FinalReport.session_id == interview.id))
        items.append({
            "session_id": interview.id,
            "candidate_id": candidate.id,
            "resume_name": candidate.resume_filename or "Resume",
            "profile_name": candidate.name,
            "job_role": interview.job_role,
            "status": interview.status,
            "started_at": interview.started_at.isoformat() if interview.started_at else None,
            "ended_at": interview.ended_at.isoformat() if interview.ended_at else None,
            "report_available": report is not None,
            "overall_score": report.overall_score if report else None,
            "question_count": db.scalar(select(func.count(QuestionAsked.id)).where(
                QuestionAsked.session_id == interview.id, QuestionAsked.is_followup.is_(False),
            )) or 0,
        })
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    """Liveness check; does not report configuration or candidate data."""
    return {"status": "ok", "service": "backend"}


@app.get("/ready", tags=["health"])
async def readiness() -> dict[str, object]:
    """Require only the database/schema; report optional integrations as diagnostics."""
    dependencies: dict[str, bool] = {
        "database": False,
        "database_schema": False,
    }
    optional_dependencies: dict[str, bool] = {
        "ai_provider": False,
        "confidence": False,
    }
    diagnostics: list[str] = []
    migration_revision: str | None = None
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        dependencies["database"] = True
    except SQLAlchemyError as error:
        diagnostics.append("database_unavailable")
        logger.warning("Backend database readiness failed (%s)", type(error).__name__)

    if dependencies["database"]:
        try:
            with engine.connect() as connection:
                migration_revision = connection.execute(
                    text("SELECT version_num FROM alembic_version ORDER BY version_num DESC LIMIT 1")
                ).scalar_one_or_none()
            dependencies["database_schema"] = migration_revision == "0006_user_accounts_ownership"
            if not dependencies["database_schema"]:
                diagnostics.append("database_migrations_required")
        except SQLAlchemyError as error:
            diagnostics.append("database_migration_version_unavailable")
            logger.warning("Backend migration readiness failed (%s)", type(error).__name__)

    if settings.ai_provider == "gemini":
        optional_dependencies["ai_provider"] = bool(
            settings.gemini_api_key and settings.gemini_api_key.get_secret_value().strip()
        )
        if not optional_dependencies["ai_provider"]:
            diagnostics.append("gemini_api_key_not_configured")
    checks = {"confidence": f"{settings.confidence_service_url.rstrip('/')}/health"}
    if settings.ai_provider == "qwen":
        checks["ai_provider"] = f"{settings.llm_service_url.rstrip('/')}/health"
    async with httpx.AsyncClient(timeout=settings.service_timeout_seconds) as client:
        for name, url in checks.items():
            try:
                response = await client.get(url)
                response_body = response.json()
                optional_dependencies[name] = (
                    response.is_success
                    and isinstance(response_body, dict)
                    and response_body.get("status") == "ok"
                    and (name != "ai_provider" or response_body.get("model_loaded") is True)
                )
                if not optional_dependencies[name]:
                    diagnostics.append(f"{name}_unavailable")
            except (httpx.HTTPError, ValueError, AttributeError):
                diagnostics.append(f"{name}_unavailable")
                logger.warning("Backend readiness check failed for %s service", name)

    status = "ok" if all(dependencies.values()) else "not_ready"
    if status != "ok":
        raise HTTPException(
            status_code=503,
            detail={
                "status": status,
                "dependencies": dependencies,
                "optional_dependencies": optional_dependencies,
                "diagnostics": diagnostics,
                "migration_revision": migration_revision,
            },
        )
    return {
        "status": status,
        "service": "backend",
        "dependencies": dependencies,
        "optional_dependencies": optional_dependencies,
        "diagnostics": diagnostics,
        "migration_revision": migration_revision,
    }


def _safe_filename(filename: str | None) -> str:
    original = Path(filename or "resume").name
    suffix = Path(original).suffix.casefold()
    if suffix not in ALLOWED_SUFFIXES:
        raise HTTPException(status_code=400, detail="Only PDF and DOCX resumes are supported.")
    return f"{uuid.uuid4().hex}{suffix}"


def _grounding_failure_code(detail: str) -> str:
    """Map validation details to safe diagnostic codes without logging resume text."""
    lowered = detail.casefold()
    if "unsupported skill tag" in lowered or "experience question skills" in lowered:
        return "unsupported_skill"
    if "role-fit questions must cite job context" in lowered or "role-specific questions require job context" in lowered:
        return "role_fit_context"
    if "resume skill matching one of their skill tags" in lowered:
        return "role_fit_skill_citation"
    if "explicitly mention a skill tag" in lowered:
        return "role_fit_question_skill"
    if "role-fit questions" in lowered:
        return "role_fit_evidence"
    if "resume-only interviews" in lowered:
        return "unexpected_job_fit"
    if "experience claims must be grounded" in lowered:
        return "experience_claim_wrong_type"
    if "experience claims must cite" in lowered or "experience questions must cite" in lowered:
        return "experience_claim_missing_citation"
    if "experience question skills" in lowered:
        return "experience_skill_evidence"
    if "introduced named fact" in lowered or "unsupported by its cited project" in lowered:
        return "experience_named_fact"
    if "cited a fact" in lowered:
        citation = re.search(
            r"source='(resume|job_role|job_description)', section='(skills|projects|experience|education|domains|job_role|job_description)'",
            detail,
        )
        if citation:
            source, section = citation.groups()
            return f"invalid_citation_{source}_{section}"
        return "invalid_citation"
    if "grounding citation" in lowered:
        return "invalid_citation"
    if "unrelated to its cited facts" in lowered:
        return "question_citation_mismatch"
    if "duplicate" in lowered:
        return "duplicate_question"
    if "category distribution" in lowered:
        return "category_distribution"
    if "invalid question structure" in lowered or "invalid question" in lowered:
        return "invalid_question"
    return "grounding_validation"


def _grounding_failure_message(code: str) -> str:
    messages = {
        "unsupported_skill": "A skill tag was not supported by this session's resume or job evidence.",
        "role_fit_context": "A role-fit question must cite job context supplied to this session.",
        "role_fit_skill_citation": "A role-fit question must cite a resume skill matching one of its skill tags.",
        "role_fit_question_skill": "A role-fit question must explicitly mention a skill tag supported by its cited resume skill.",
        "role_fit_evidence": "A role-fit question must cite this session's job context and a relevant resume skill.",
        "unexpected_job_fit": "Resume-only interviews cannot contain job-specific role-fit questions.",
        "invalid_citation": "A citation did not match evidence supplied for this candidate and session.",
        "invalid_citation_resume_skills": "A resume skill citation did not match the skills extracted for this candidate.",
        "invalid_citation_resume_projects": "A project citation did not match this candidate's supplied project facts.",
        "invalid_citation_resume_experience": "An experience citation did not match this candidate's supplied work facts.",
        "invalid_citation_resume_education": "An education citation did not match this candidate's supplied education facts.",
        "invalid_citation_resume_domains": "A domain citation did not match this candidate's supplied profile facts.",
        "invalid_citation_job_role_job_role": "A job-role citation did not match the role supplied to this session.",
        "invalid_citation_job_description_job_description": "A job-description citation did not match this session's supplied description.",
        "unsupported_experience_claim": "An experience claim was not supported by its cited resume project or experience facts.",
        "experience_claim_wrong_type": "A question making an experience claim used a grounding type that does not represent resume experience or supported job fit.",
        "experience_claim_missing_citation": "An experience claim did not cite an exact resume project or work-experience fact.",
        "experience_skill_evidence": "An experience question used a skill tag unsupported by its project or experience evidence.",
        "experience_named_fact": "A named project, tool, outcome, or action was not supported by the cited resume facts.",
        "question_citation_mismatch": "A question was not sufficiently connected to its cited evidence.",
        "duplicate_question": "The generated set contained duplicate or near-duplicate questions.",
        "category_distribution": "The generated question categories did not match this interview mode.",
        "invalid_question": "The provider returned an invalid question structure.",
        "grounding_validation": "The generated questions did not satisfy resume and session grounding checks.",
    }
    return messages.get(code, messages["grounding_validation"])


def _grounding_correction_feedback(
    code: str, *, has_job_role: bool, has_job_description: bool,
) -> str:
    """Give the provider a precise but content-free correction instruction."""
    feedback = {
        "unsupported_skill": (
            "A skill tag was unsupported. Use only a skill in the supplied resume_skill_evidence or a skill "
            "explicitly present in a supplied cited fact, and cite that evidence."
        ),
        "role_fit_context": "Cite only exact job_role or job_description facts actually supplied in this request.",
        "role_fit_skill_citation": (
            "Add an exact resume skills citation whose normalized skill matches at least one skill_tag. "
            "Do not use an unrelated skill citation."
        ),
        "role_fit_question_skill": "Mention the cited resume skill in the role-fit question and include it as a skill_tag.",
        "role_fit_evidence": (
            "A role-fit question must cite exact supplied job context and a resume skill that appears in both "
            "the question and its skill_tags."
        ),
        "unexpected_job_fit": (
            "This is a resume-only interview. Do not generate Role-Specific categories or job_fit grounding; "
            "use the supplied resume-only category distribution."
        ),
        "invalid_citation": (
            "Replace each invalid citation with an exact supplied fact from the same source and section; "
            "do not paraphrase, add, or omit evidence words."
        ),
        "invalid_citation_resume_skills": (
            "Cite the exact extracted profile skill. A punctuation or case alias is allowed only if it normalizes "
            "to that skill; do not cite a skill absent from the extracted skills."
        ),
        "invalid_citation_resume_projects": "Use an exact supplied project fact or concatenate adjacent project fragments in order without adding words.",
        "invalid_citation_resume_experience": "Use an exact supplied experience fact or concatenate adjacent experience fragments in order without adding words.",
        "invalid_citation_resume_education": "Use an exact supplied education fact; do not paraphrase or invent evidence.",
        "invalid_citation_resume_domains": "Use an exact supplied domain fact; do not paraphrase or invent evidence.",
        "invalid_citation_job_role_job_role": "Copy the supplied job_role value exactly into its citation; do not add surrounding words.",
        "invalid_citation_job_description_job_description": "Copy an exact sentence or adjacent supplied job-description facts; do not paraphrase or add words.",
        "unsupported_experience_claim": (
            "Remove unsupported named project, tool, outcome, or experience claims, or cite the exact supplied "
            "resume project/experience fact that supports them."
        ),
        "experience_claim_wrong_type": (
            "For an experience statement, use resume_experience and cite a supporting resume project/experience fact. "
            "For a Role-Specific job-fit question, use job_fit and cite job context, a matching resume skill, and any "
            "project/experience fact needed for the experience wording. Otherwise rewrite as a hypothetical."
        ),
        "experience_claim_missing_citation": (
            "Do not imply the candidate performed work unless an exact supplied resume project/experience fact is cited; "
            "otherwise rewrite as a hypothetical skill question."
        ),
        "experience_skill_evidence": "Use only skill tags supported by the cited project/experience facts or explicit resume skills.",
        "experience_named_fact": "Remove the unsupported named claim or cite its exact supplied resume project/experience fact.",
        "question_citation_mismatch": "Rewrite the question so its concrete topic is supported by its exact citations.",
        "duplicate_question": "Rewrite duplicate questions so every question tests a distinct topic.",
        "category_distribution": "Use exactly the category distribution supplied for this interview mode.",
        "invalid_question": "Return the complete requested set using the exact structured schema and supported citations.",
        "grounding_validation": "Correct the grounding issue using only supplied resume and this session's job evidence.",
    }
    message = feedback.get(code, feedback["grounding_validation"])
    if code == "experience_claim_missing_citation" and (has_job_role or has_job_description):
        message = (
            "For job_fit, ask how an explicitly listed resume skill relates to the supplied job context and cite both. "
            "Do not claim prior experience or work unless you also cite the exact supporting resume project/experience fact."
        )
    if code == "invalid_citation" or code.startswith("invalid_citation_"):
        if has_job_role and has_job_description:
            available_job_sources = "This request supplied both job_role and job_description."
        elif has_job_role:
            available_job_sources = "This request supplied job_role only; no job_description is available to cite."
        elif has_job_description:
            available_job_sources = "This request supplied job_description only; no job_role is available to cite."
        else:
            available_job_sources = "This request supplied no job context; cite resume facts only."
        message = f"{message} {available_job_sources}"
    return message


def _validate_question_response(
    payload: object,
    profile: dict[str, list[str]],
    count: int,
    *,
    job_role: str | None = None,
    job_description: str | None = None,
) -> list[dict[str, object]]:
    if not isinstance(payload, dict) or not isinstance(payload.get("questions"), list):
        raise HTTPException(status_code=502, detail="Question service returned an invalid response.")
    items = payload["questions"]
    if len(items) != count:
        raise HTTPException(status_code=502, detail="AI provider returned fewer or more questions than requested.")
    validated: list[dict[str, object]] = []
    seen: list[str] = []
    generic_question_words = set(
        "a an and are as at be been being between by can could did do does for from had has have he her how "
        "i if in into is it its may might of on or our should that the their them then there these they this "
        "those through to us was we were what when where which who why will with would you your candidate "
        "describe tell explain discuss walk talk outline give share reflect think consider approach strategy "
        "method project experience skill skills role question technical general relevant related specific "
        "detail details deeper deep dive use used using build built develop developed create created make made "
        "work worked working system systems process steps step would did you how can your during based "
        "background ability able support matter handle handled implement implementation design designed "
        "tradeoff choice choices affect affected impact improve improveing manage managing address addressed "
        "explaination explainations given".split()
    )

    def words(value: str) -> set[str]:
        return {
            token.strip("._-")
            for token in re.findall(r"[a-z0-9+#._-]{2,}", value.casefold())
            if len(token.strip("._-")) >= 2
        }

    def tag_matches_fact(tag: str, fact: str) -> bool:
        normalized_tag = normalize_skill(tag)
        if not normalized_tag:
            return False
        if normalized_tag in match_skills(fact):
            return True
        tag_words = words(normalized_tag)
        fact_words = words(fact)
        return bool(tag_words) and tag_words <= fact_words

    def citation_matches_facts(citation: str, facts: list[str], *, max_adjacent_facts: int = 4) -> bool:
        """Accept one exact fact or its adjacent parser fragments, ignoring punctuation only."""
        citation_tokens = re.findall(r"[a-z0-9]+(?:[+#]+)?", citation.casefold())
        if not citation_tokens:
            return False
        token_facts = [
            re.findall(r"[a-z0-9]+(?:[+#]+)?", fact.casefold())
            for fact in facts if isinstance(fact, str)
        ]
        for start in range(len(token_facts)):
            joined: list[str] = []
            for part in token_facts[start:start + max_adjacent_facts]:
                joined.extend(part)
                if joined == citation_tokens:
                    return True
                if len(joined) >= len(citation_tokens) or citation_tokens[:len(joined)] != joined:
                    break
        return False

    job_description_facts = [
        part.strip()
        for part in re.split(r"(?:\r?\n)+|(?<=[.!?])\s+", job_description or "")
        if len(part.strip()) >= 8
    ]
    for item in items:
        if not isinstance(item, dict):
            raise HTTPException(status_code=502, detail="Question service returned an invalid question.")
        question = item.get("question")
        category = item.get("category")
        difficulty = item.get("difficulty")
        tags = item.get("skill_tags", item.get("expected_concepts"))
        citations = item.get("supporting_facts")
        grounding_type = item.get("grounding_type")
        if (
            not isinstance(question, str)
            or not question.strip()
            or not isinstance(category, str)
            or category not in QUESTION_CATEGORIES
            or not isinstance(difficulty, str)
            or difficulty not in {"easy", "medium", "hard"}
            or not isinstance(tags, list)
            or not tags
            or len(tags) > 5
            or any(not isinstance(tag, str) or not tag.strip() for tag in tags)
            or not isinstance(citations, list)
            or not citations
            or len(citations) > 4
            or grounding_type not in {"resume_experience", "general_technical", "job_fit"}
        ):
            raise HTTPException(status_code=502, detail="Question service returned an invalid question structure.")
        verified_citations: list[dict[str, str]] = []
        for citation in citations:
            if not isinstance(citation, dict):
                raise HTTPException(status_code=502, detail="Question service returned an invalid grounding citation.")
            source, section, fact = citation.get("source"), citation.get("section"), citation.get("fact")
            if not all(isinstance(value, str) and value.strip() for value in (source, section, fact)):
                raise HTTPException(status_code=502, detail="Question service returned an invalid grounding citation.")
            fact = fact.strip()
            if source == "resume":
                allowed_facts = profile.get(section, []) if section in profile else []
            elif source == "job_role" and section == "job_role" and job_role:
                allowed_facts = [job_role]
            elif source == "job_description" and section == "job_description":
                allowed_facts = job_description_facts
            else:
                allowed_facts = []
            if source == "resume" and section == "skills":
                alias_match = next(
                    (allowed for allowed in allowed_facts if normalize_skill(fact) == normalize_skill(allowed)),
                    None,
                )
                if alias_match is not None:
                    # Store the exact profile evidence even when Gemini used a harmless alias.
                    fact = alias_match
            if not citation_matches_facts(fact, allowed_facts):
                raise HTTPException(
                    status_code=502,
                    detail=(
                        f"Question {len(validated) + 1} cited a fact that was not supplied in this session "
                        f"(source={source!r}, section={section!r}). Cite an exact supplied fact or rewrite the question."
                    ),
                )
            verified_citations.append({"source": source, "section": section, "fact": fact})
        cited_facts = [item["fact"] for item in verified_citations]
        explicit_resume_skills = {normalize_skill(skill) for skill in profile.get("skills", [])}
        unsupported_tags = [
            tag for tag in tags
            if not (
                normalize_skill(tag) in explicit_resume_skills
                or any(tag_matches_fact(tag, fact) for fact in cited_facts)
            )
        ]
        if unsupported_tags:
            logger.warning(
                "Question grounding rejected unsupported skill item=%d citation_sections=%s",
                len(validated), sorted({item["section"] for item in verified_citations}),
            )
            raise HTTPException(
                status_code=502,
                detail=(
                    f"Question service returned unsupported skill tag '{unsupported_tags[0]}'. "
                    "Retry generation after checking the extracted resume skills or job description."
                ),
            )
        source_words = words(" ".join(cited_facts))
        question_words = words(question)
        cited_skill_labels = set().union(*(set(match_skills(fact)) for fact in cited_facts))
        question_skill_labels = set(match_skills(question))
        if not (
            ((question_words - generic_question_words) & source_words)
            or (question_skill_labels & cited_skill_labels)
        ):
            raise HTTPException(status_code=502, detail="Question service returned a question unrelated to its cited facts.")
        makes_experience_claim = bool(re.search(
            r"\b(?:your\s+(?:project|internship|experience|work|background)|during\s+(?:your\s+)?(?:internship|employment|research|project)|"
            r"you\s+(?:developed|built|conducted|implemented|worked|used|performed|created|designed))\b",
            question,
            flags=re.IGNORECASE,
        ))
        project_experience_cites = [
            item for item in verified_citations
            if item["source"] == "resume" and item["section"] in {"projects", "experience"}
        ]
        resume_skill_cites = [
            item for item in verified_citations
            if item["source"] == "resume" and item["section"] == "skills"
        ]
        if (
            grounding_type == "resume_experience"
            and not makes_experience_claim
            and (project_experience_cites or resume_skill_cites)
            and category not in {"Project", "Deep Dive"}
        ):
            has_job_context = any(item["source"] in {"job_role", "job_description"} for item in verified_citations)
            grounding_type = "job_fit" if category == "Role-Specific" and has_job_context else "general_technical"
        if makes_experience_claim and grounding_type not in {"resume_experience", "job_fit"}:
            raise HTTPException(status_code=502, detail="Experience claims must be grounded in a resume project or experience fact.")
        if makes_experience_claim and not project_experience_cites:
            raise HTTPException(status_code=502, detail="Experience claims must cite a resume project or experience fact.")
        if category == "Role-Specific" and grounding_type != "job_fit":
            raise HTTPException(status_code=502, detail="Role-Specific questions require job context and job-fit grounding.")
        if grounding_type == "resume_experience" or makes_experience_claim:
            if not project_experience_cites:
                raise HTTPException(status_code=502, detail="Experience questions must cite a resume project or experience fact.")
            experience_words = words(" ".join(item["fact"] for item in project_experience_cites))
            if any(
                normalize_skill(tag) not in explicit_resume_skills
                and not any(tag_matches_fact(tag, item["fact"]) for item in project_experience_cites)
                for tag in tags
            ):
                raise HTTPException(status_code=502, detail="Experience question skills must be supported by the cited project or experience fact.")
            named_entities = re.findall(r"\b(?:[A-Z][A-Za-z0-9+#._-]{1,}|[A-Z]{2,}(?:-[A-Z0-9]+)*)\b", question)
            if named_entities and named_entities[0].casefold() in generic_question_words:
                named_entities = named_entities[1:]
            unsupported_entities = [
                entity for entity in named_entities
                if words(entity) - experience_words
                and not any(tag_matches_fact(entity, item["fact"]) for item in project_experience_cites)
            ]
            # If Gemini names a project/person/tool that exists in another exact
            # project or experience fact for this candidate, attach that source
            # fact rather than rejecting a valid claim for an omitted citation.
            for entity in list(unsupported_entities):
                matching_fact = next((
                    (section, fact)
                    for section in ("projects", "experience")
                    for fact in profile.get(section, [])
                    if isinstance(fact, str) and tag_matches_fact(entity, fact)
                ), None)
                if matching_fact and len(verified_citations) < 4:
                    section, fact = matching_fact
                    citation = {"source": "resume", "section": section, "fact": fact}
                    if citation not in verified_citations:
                        verified_citations.append(citation)
                    if citation not in project_experience_cites:
                        project_experience_cites.append(citation)
                    unsupported_entities.remove(entity)
            experience_words = words(" ".join(item["fact"] for item in project_experience_cites))
            unsupported_entities = [
                entity for entity in unsupported_entities
                if words(entity) - experience_words
                and not any(tag_matches_fact(entity, item["fact"]) for item in project_experience_cites)
            ]
            if unsupported_entities:
                raise HTTPException(
                    status_code=502,
                    detail=(
                        f"Question {len(validated) + 1} introduced named fact(s) unsupported by its cited project or experience facts: "
                        f"{', '.join(unsupported_entities)}. Cite the exact resume fact or rewrite the claim."
                    ),
                )
        if grounding_type == "job_fit":
            if not (job_role or job_description):
                raise HTTPException(status_code=502, detail="Resume-only interviews cannot contain job-specific role-fit questions.")
            if category != "Role-Specific":
                raise HTTPException(status_code=502, detail="Job-fit questions must use the Role-Specific category.")
            has_job_context = any(item["source"] in {"job_role", "job_description"} for item in verified_citations)
            cited_resume_skills = {
                normalize_skill(item["fact"])
                for item in verified_citations
                if item["source"] == "resume" and item["section"] == "skills"
            }
            tagged_skills = {normalize_skill(tag) for tag in tags}
            question_skills = set(match_skills(question))
            if not has_job_context:
                raise HTTPException(status_code=502, detail="Role-fit questions must cite job context supplied to this session.")
            if not (cited_resume_skills & tagged_skills):
                raise HTTPException(status_code=502, detail="Role-fit questions must cite a resume skill matching one of their skill tags.")
            if not (cited_resume_skills & question_skills):
                raise HTTPException(status_code=502, detail="Role-fit questions must explicitly mention a skill tag supported by their cited resume skill.")
        if category in {"Project", "Deep Dive"} and grounding_type != "resume_experience":
            raise HTTPException(status_code=502, detail="Project questions must be grounded in resume experience.")
        if any(questions_are_near_duplicate(question, existing) for existing in seen):
            raise HTTPException(status_code=502, detail="Question service returned duplicate or near-duplicate questions.")
        seen.append(question)
        validated.append({
            "question": question.strip(),
            "category": category,
            "difficulty": difficulty,
            "expected_concepts": tags,
            "skill_tags": tags,
            "supporting_facts": verified_citations,
            "grounding_type": grounding_type,
        })
    actual_distribution = {
        category: sum(question["category"] == category for question in validated)
        for category in QUESTION_CATEGORIES
    }
    job_targeted = bool(job_role or job_description)
    if actual_distribution != category_distribution(count, job_targeted=job_targeted):
        raise HTTPException(status_code=502, detail="Question service returned an invalid category distribution.")
    return validated


@app.post("/resume/upload", response_model=ResumeUploadResponse, tags=["resume"])
async def upload_resume(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ResumeUploadResponse:
    """Parse a bounded PDF/DOCX and atomically persist a unique file and its records."""
    stored_name = _safe_filename(file.filename)
    content = await file.read(settings.max_upload_size_bytes + 1)
    if not content:
        raise HTTPException(status_code=400, detail="The uploaded resume is empty.")
    if len(content) > settings.max_upload_size_bytes:
        raise HTTPException(status_code=413, detail="The uploaded resume exceeds the size limit.")
    if stored_name.endswith(".pdf") and not content.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="The uploaded file is not a valid PDF document.")
    if stored_name.endswith(".docx") and not content.startswith(b"PK"):
        raise HTTPException(status_code=400, detail="The uploaded file is not a valid DOCX document.")
    if stored_name.endswith(".docx"):
        try:
            with zipfile.ZipFile(BytesIO(content)) as archive:
                members = archive.infolist()
                expanded_size = sum(member.file_size for member in members)
                if (
                    "word/document.xml" not in archive.namelist()
                    or len(members) > 500
                    or expanded_size > 50 * 1024 * 1024
                ):
                    raise HTTPException(status_code=400, detail="The DOCX document is invalid or too complex.")
        except zipfile.BadZipFile as error:
            raise HTTPException(status_code=400, detail="The uploaded file is not a valid DOCX document.") from error

    temporary_path: Path | None = None
    try:
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        temporary_path = UPLOAD_DIR / f".{uuid.uuid4().hex}.tmp{Path(stored_name).suffix}"
        with temporary_path.open("xb") as temp_file:
            temp_file.write(content)
        profile = parse_resume(temporary_path)
    except Exception as error:
        logger.info("Resume parsing failed (%s)", type(error).__name__)
        raise HTTPException(status_code=422, detail="The resume could not be parsed.") from error
    finally:
        if temporary_path:
            temporary_path.unlink(missing_ok=True)

    stored_path = UPLOAD_DIR / stored_name
    extracted_data = profile.to_dict()
    profile_data = profile.to_dict()
    candidate_name = profile_data.pop("candidate_name", None)
    created_file = False
    try:
        with stored_path.open("xb") as destination:
            created_file = True
            destination.write(content)
        candidate = Candidate(
            name=(candidate_name or "Candidate")[:255],
            owner_user_id=user.id,
            resume_filename=Path(file.filename or "resume").name[:255],
            resume_file_path=str(stored_path),
        )
        db.add(candidate)
        db.flush()
        db.add(ResumeProfile(
            candidate_id=candidate.id,
            extracted_data=extracted_data,
            edited_fields=[],
            **profile_data,
        ))
        interview = InterviewSession(candidate_id=candidate.id, status="active")
        db.add(interview)
        db.flush()
        db.refresh(candidate)
        db.refresh(interview)
        db.commit()
    except (OSError, SQLAlchemyError) as error:
        db.rollback()
        if created_file:
            stored_path.unlink(missing_ok=True)
        logger.error("Resume persistence failed (%s)", type(error).__name__)
        raise HTTPException(status_code=503, detail="Resume data could not be stored.") from error

    return ResumeUploadResponse(
        filename=Path(file.filename or "resume").name,
        candidate_name=candidate_name,
        candidate_id=candidate.id,
        session_id=interview.id,
        **profile_data,
    )


@app.post("/interview/generate", response_model=GenerateQuestionsResponse, tags=["interview"])
async def generate_interview_questions(
    request: GenerateQuestionsRequest,
    db: Session = Depends(get_db),
    provider: AIProvider = Depends(get_ai_provider),
    user: User = Depends(get_current_user),
) -> dict[str, object]:
    """Generate the requested number of validated questions using the configured AI provider."""
    interview = db.scalar(
        select(InterviewSession)
        .join(Candidate, Candidate.id == InterviewSession.candidate_id)
        .where(
            InterviewSession.id == request.session_id,
            Candidate.owner_user_id == user.id,
        )
        .with_for_update()
    )
    if not interview or interview.candidate_id != request.candidate_id:
        raise HTTPException(status_code=404, detail="Candidate, profile, or interview session not found.")
    candidate = db.get(Candidate, interview.candidate_id)
    profile = db.scalar(select(ResumeProfile).where(ResumeProfile.candidate_id == interview.candidate_id))
    if not candidate or not profile:
        raise HTTPException(status_code=404, detail="Candidate, profile, or interview session not found.")
    if db.scalar(select(QuestionAsked.id).where(QuestionAsked.session_id == interview.id).limit(1)):
        raise HTTPException(status_code=409, detail="Questions have already been generated for this session.")
    if not any((profile.skills, profile.projects, profile.experience, profile.education, profile.domain_tags)):
        raise HTTPException(status_code=422, detail="The candidate profile has no information for question generation.")
    payload = {
        "skills": profile.skills or [],
        "projects": profile.projects or [],
        "experience": profile.experience or [],
        "education": profile.education or [],
        "domains": profile.domain_tags or [],
    }
    try:
        generated_response = await provider.generate_questions(
            payload,
            job_role=request.job_role,
            job_description=request.job_description,
            count=request.count,
        )

        def validate_provider_response(response: object) -> list[dict[str, object]]:
            if isinstance(response, GeneratedQuestions):
                try:
                    response.validate_requested_count(request.count)
                except ValueError as error:
                    raise AIInvalidResponse("AI provider returned an incomplete question set.") from error
                provider_payload: object = response.model_dump()
            else:
                provider_payload = response
            return _validate_question_response(
                provider_payload,
                payload,
                request.count,
                job_role=request.job_role,
                job_description=request.job_description,
            )

        try:
            generated = validate_provider_response(generated_response)
        except HTTPException as first_validation_error:
            regenerate = getattr(provider, "regenerate_questions", None)
            if first_validation_error.status_code != 502 or not callable(regenerate):
                raise
            failure_code = _grounding_failure_code(str(first_validation_error.detail))
            logger.warning(
                "Question grounding rejected provider=%s stage=backend_validation attempt=1 issue=%s; requesting one correction pass",
                provider.name, failure_code,
            )
            try:
                regenerated_response = await regenerate(
                    payload,
                    job_role=request.job_role,
                    job_description=request.job_description,
                    count=request.count,
                    validation_feedback=_grounding_correction_feedback(
                        failure_code,
                        has_job_role=bool(request.job_role),
                        has_job_description=bool(request.job_description),
                    ),
                )
                generated = validate_provider_response(regenerated_response)
            except HTTPException as final_validation_error:
                logger.warning(
                    "Question generation rejected provider=%s stage=backend_validation attempts=2 issue=%s",
                    provider.name,
                    _grounding_failure_code(str(final_validation_error.detail)),
                )
                first_message = _grounding_failure_message(failure_code)
                final_message = _grounding_failure_message(_grounding_failure_code(str(final_validation_error.detail)))
                raise HTTPException(
                    status_code=502,
                    detail=(
                        "Question generation failed grounding validation after one correction. "
                        f"Initial issue: {first_message} Correction issue: {final_message}"
                    ),
                ) from final_validation_error
    except AIProviderQuotaExceeded as error:
        raise HTTPException(status_code=429, detail=str(error)) from error
    except AIProviderTimeout as error:
        raise HTTPException(status_code=504, detail=str(error)) from error
    except (AIProviderNotConfigured, AIModelUnavailable) as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except AIInvalidResponse as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    except AIProviderError as error:
        logger.warning("AI provider request failed provider=%s error_type=%s", provider.name, type(error).__name__)
        raise HTTPException(status_code=503, detail="Question generation is temporarily unavailable.") from error

    saved = [
        QuestionAsked(
            session_id=interview.id,
            question_text=str(item["question"]),
            expected_concepts=item["expected_concepts"],
            difficulty=str(item["difficulty"]),
            category=str(item["category"]),
            supporting_facts=item["supporting_facts"],
            grounding_type=str(item["grounding_type"]),
            is_followup=False,
        )
        for item in generated
    ]
    try:
        interview.job_role = request.job_role
        interview.job_description = request.job_description
        db.add_all(saved)
        db.commit()
        for question in saved:
            db.refresh(question)
    except SQLAlchemyError as error:
        db.rollback()
        logger.error("Question persistence failed (%s)", type(error).__name__)
        raise HTTPException(status_code=503, detail="Generated questions could not be stored.") from error
    return {
        "candidate_id": candidate.id,
        "session_id": interview.id,
        "generator": provider.name,
        "questions": [
            {
                "id": question.id,
                "question": question.question_text,
                "category": item["category"],
                "difficulty": question.difficulty,
                "expected_concepts": question.expected_concepts,
                "skill_tags": item["skill_tags"],
                "supporting_facts": question.supporting_facts,
                "grounding_type": question.grounding_type,
            }
            for question, item in zip(saved, generated, strict=True)
        ],
    }


@app.get("/interview/{session_id}", tags=["interview"])
def get_interview(
    session_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, object]:
    interview = _owned_session(db, user, session_id)
    candidate = db.get(Candidate, interview.candidate_id)
    profile = db.scalar(select(ResumeProfile).where(ResumeProfile.candidate_id == interview.candidate_id))
    primary_questions = db.scalars(select(QuestionAsked).where(
        QuestionAsked.session_id == interview.id,
        QuestionAsked.is_followup.is_(False),
    )).all()
    primary_question_ids = {question.id for question in primary_questions}
    questions = db.scalars(
        select(QuestionAsked).where(QuestionAsked.session_id == interview.id).order_by(QuestionAsked.id)
    ).all()
    questions = [
        question for question in questions
        if not question.is_followup or question.parent_question_id in primary_question_ids
    ]
    answers = db.scalars(
        select(Answer).join(QuestionAsked).where(QuestionAsked.session_id == session_id).order_by(Answer.id)
    ).all()
    return {
        "session_id": interview.id,
        "candidate_id": interview.candidate_id,
        "status": interview.status,
        "job_role": interview.job_role,
        "job_description": interview.job_description,
        "candidate": {"name": candidate.name if candidate else None},
        "profile": {
            "skills": profile.skills or [],
            "experience_years": profile.experience_years,
            "experience": profile.experience or [],
            "projects": profile.projects or [],
            "education": profile.education or [],
            "domain_tags": profile.domain_tags or [],
        } if profile else None,
        "questions": [
            {
                "id": question.id,
                "question": question.question_text,
                "difficulty": question.difficulty,
                "expected_concepts": question.expected_concepts or [],
                "skill_tags": question.expected_concepts or [],
                "supporting_facts": question.supporting_facts or [],
                "grounding_type": question.grounding_type or "legacy",
                "category": question.category,
                "is_followup": question.is_followup,
                "parent_question_id": question.parent_question_id,
                "answers": [
                    {
                        "id": answer.id,
                        "answer": answer.transcript_text,
                        "evaluation": answer.evaluation_json if answer.evaluation_json and "technical_correctness" in answer.evaluation_json else None,
                        "legacy_evaluation": answer.legacy_evaluation_json or (answer.evaluation_json if answer.evaluation_json and "technical_correctness" not in answer.evaluation_json else None),
                        "evaluation_status": _answer_evaluation_status(answer),
                    }
                    for answer in question.answers
                ],
                "follow_ups": [
                    {
                        "id": child.id,
                        "question": child.question_text,
                        "difficulty": child.difficulty,
                        "category": child.category,
                        "is_followup": True,
                        "parent_question_id": question.id,
                        "expected_concepts": child.expected_concepts or [],
                        "supporting_facts": child.supporting_facts or [],
                        "grounding_type": child.grounding_type or "legacy",
                        "answers": [
                            {
                                "id": child_answer.id,
                                "answer": child_answer.transcript_text,
                                "evaluation": child_answer.evaluation_json if child_answer.evaluation_json and "technical_correctness" in child_answer.evaluation_json else None,
                                "legacy_evaluation": child_answer.legacy_evaluation_json or (child_answer.evaluation_json if child_answer.evaluation_json and "technical_correctness" not in child_answer.evaluation_json else None),
                                "evaluation_status": _answer_evaluation_status(child_answer),
                            }
                            for child_answer in child.answers
                        ],
                    }
                    for child in question.follow_ups if child.session_id == interview.id
                ],
            }
            for question in questions
        ],
    }


@app.get("/interview/{session_id}/questions", tags=["interview"])
def get_interview_questions(
    session_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, object]:
    interview = _owned_session(db, user, session_id)
    primary_question_ids = set(db.scalars(select(QuestionAsked.id).where(
        QuestionAsked.session_id == interview.id,
        QuestionAsked.is_followup.is_(False),
    )).all())
    questions = db.scalars(
        select(QuestionAsked).where(QuestionAsked.session_id == interview.id).order_by(QuestionAsked.id)
    ).all()
    questions = [
        question for question in questions
        if not question.is_followup or question.parent_question_id in primary_question_ids
    ]
    return {
        "session_id": session_id,
        "questions": [
            {
                "id": item.id,
                "question": item.question_text,
                "category": item.category,
                "difficulty": item.difficulty,
                "expected_concepts": item.expected_concepts or [],
                "skill_tags": item.expected_concepts or [],
                "supporting_facts": item.supporting_facts or [],
                "grounding_type": item.grounding_type or "legacy",
                "is_followup": item.is_followup,
                "parent_question_id": item.parent_question_id,
            }
            for item in questions
        ],
    }


def _follow_up_for_answer(db: Session, answer: Answer) -> dict[str, object] | None:
    parent = db.get(QuestionAsked, answer.question_id)
    if not parent:
        return None
    question = db.scalar(
        select(QuestionAsked)
        .where(
            QuestionAsked.parent_question_id == parent.id,
            QuestionAsked.session_id == parent.session_id,
            QuestionAsked.is_followup.is_(True),
        )
        .order_by(QuestionAsked.id.desc())
        .limit(1)
    )
    if not question:
        return None
    return {"id": question.id, "question": question.question_text, "is_followup": True}


def _scoped_evaluation_profile(profile: ResumeProfile, question: QuestionAsked) -> dict[str, object]:
    """Send Gemini only source facts relevant to this exact question when possible."""
    profile_sections = {
        "skills": profile.skills or [],
        "projects": profile.projects or [],
        "experience": profile.experience or [],
        "education": profile.education or [],
        "domains": profile.domain_tags or [],
    }
    citations = [
        item for item in (question.supporting_facts or [])
        if isinstance(item, dict) and item.get("source") == "resume"
        and item.get("section") in profile_sections and isinstance(item.get("fact"), str)
    ]
    selected: dict[str, list[str]] = {section: [] for section in profile_sections}
    for citation in citations:
        fact = citation["fact"]
        section = citation["section"]
        if fact in profile_sections[section] and fact not in selected[section]:
            selected[section].append(fact)

    grounding_status = "cited"
    if not citations:
        # Legacy questions predate citations; recover a small question-specific slice without
        # pretending that these retrospectively selected facts were verified citations.
        grounding_status = "legacy_unverified"
        query_words = set(re.findall(
            r"[a-z0-9+#._-]{2,}",
            (question.question_text + " " + " ".join(question.expected_concepts or [])).casefold(),
        ))
        generic = {"how", "what", "which", "where", "when", "why", "would", "could", "should", "you", "your", "the", "and", "for", "from", "with", "this", "that", "project", "question", "experience"}
        query_words -= generic
        scored: list[tuple[int, str, str]] = []
        for section, values in profile_sections.items():
            for value in values:
                if isinstance(value, str):
                    fact_words = set(re.findall(r"[a-z0-9+#._-]{2,}", value.casefold()))
                    overlap = len(query_words & fact_words)
                    if overlap:
                        scored.append((overlap, section, value))
        for _, section, value in sorted(scored, key=lambda item: item[0], reverse=True)[:5]:
            if value not in selected[section]:
                selected[section].append(value)

    related_words = set(re.findall(
        r"[a-z0-9+#._-]{2,}",
        " ".join(question.expected_concepts or []).casefold(),
    ))
    selected["skills"] = [
        skill for skill in profile_sections["skills"]
        if isinstance(skill, str)
        and (not related_words or related_words & set(re.findall(r"[a-z0-9+#._-]{2,}", skill.casefold())))
    ]
    return {
        "candidate_resume_profile": selected,
        "resume_facts": [
            {"section": section, "fact": fact}
            for section, facts in selected.items()
            for fact in facts
        ],
        "grounding_status": grounding_status,
    }


def _followup_preserves_grounding(followup_text: str, question: QuestionAsked) -> bool:
    """Reject follow-ups that introduce named project/tool facts absent from their parent context."""
    sources = [question.question_text, *(question.expected_concepts or [])]
    sources.extend(
        item.get("fact", "")
        for item in (question.supporting_facts or [])
        if isinstance(item, dict) and isinstance(item.get("fact"), str)
    )
    source_words = set(re.findall(r"[a-z0-9+#._-]{2,}", " ".join(sources).casefold()))
    entities = re.findall(r"\b(?:[A-Z][A-Za-z0-9+#._-]{1,}|[A-Z]{2,}(?:-[A-Z0-9]+)*)\b", followup_text)
    if entities and entities[0].casefold() in {"how", "what", "which", "when", "where", "why", "can", "could", "during", "describe", "tell", "explain"}:
        entities = entities[1:]
    return all(
        set(re.findall(r"[a-z0-9+#._-]{2,}", entity.casefold())) <= source_words
        for entity in entities
    )


def _answer_evaluation_status(answer: Answer) -> str:
    if answer.evaluation_json and "technical_correctness" in answer.evaluation_json:
        return "completed"
    if answer.evaluation_status == "evaluating":
        started = answer.evaluation_started_at
        if started is None:
            return "unavailable"
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        elapsed = (datetime.now(timezone.utc) - started).total_seconds()
        return "in_progress" if elapsed < settings.answer_evaluation_lease_seconds else "unavailable"
    if answer.legacy_evaluation_json or answer.evaluation_json:
        return "legacy"
    return answer.evaluation_status or "unavailable"


def _empty_answer_evaluation() -> AnswerEvaluation:
    """Explicitly score an unanswered submission without spending an AI call."""
    return AnswerEvaluation(
        technical_correctness=0,
        conceptual_understanding=0,
        relevance=0,
        completeness=0,
        practical_application=0,
        communication_clarity=0,
        strengths=[],
        missing_concepts=[],
        technical_inaccuracies=[],
        improvement_suggestions=["Provide an answer that explains your reasoning and approach."],
        stronger_answer_example="No answer was provided, so there is no example to assess.",
        summary="No answer was provided. This zero reflects the empty submission, not a semantic judgment.",
        follow_up_recommended=False,
        follow_up_question=None,
    )


def _evaluation_failure_message(error: AIProviderError) -> str:
    if isinstance(error, AIProviderQuotaExceeded):
        return "The answer was saved, but Gemini quota is unavailable. Retry evaluation later."
    if isinstance(error, AIProviderTimeout):
        return "The answer was saved, but evaluation timed out. You can retry it later."
    if isinstance(error, AIProviderNotConfigured):
        return "The answer was saved, but semantic evaluation is not configured."
    if isinstance(error, AIModelUnavailable):
        return "The answer was saved, but the configured evaluation model is unavailable."
    if isinstance(error, AIInvalidResponse):
        return "The answer was saved, but the AI returned an invalid evaluation. Retry later."
    return "The answer was saved, but semantic evaluation is temporarily unavailable."


@app.post("/interview/{session_id}/answers", response_model=AnswerOutput, tags=["answers"])
async def submit_answer(
    session_id: int,
    request: AnswerSubmission,
    db: Session = Depends(get_db),
    provider: AIProvider = Depends(get_ai_provider),
    user: User = Depends(get_current_user),
) -> AnswerOutput:
    interview = db.scalar(
        select(InterviewSession)
        .join(Candidate, Candidate.id == InterviewSession.candidate_id)
        .where(InterviewSession.id == session_id, Candidate.owner_user_id == user.id)
        .with_for_update()
    )
    if not interview:
        raise HTTPException(status_code=404, detail="Interview question not found.")
    question = db.scalar(
        select(QuestionAsked).where(
            QuestionAsked.id == request.question_id,
            QuestionAsked.session_id == interview.id,
        )
    )
    if not question:
        raise HTTPException(status_code=404, detail="Interview question not found.")
    if interview.status == "completed":
        raise HTTPException(status_code=409, detail="This interview is already completed.")
    candidate = db.get(Candidate, interview.candidate_id)
    profile = db.scalar(select(ResumeProfile).where(ResumeProfile.candidate_id == interview.candidate_id))
    if not candidate or not profile:
        raise HTTPException(status_code=404, detail="Candidate profile for this interview was not found.")
    original_question = None
    if question.parent_question_id:
        original_question = db.scalar(select(QuestionAsked).where(
            QuestionAsked.id == question.parent_question_id,
            QuestionAsked.session_id == interview.id,
            QuestionAsked.is_followup.is_(False),
        ))
        if not original_question:
            raise HTTPException(status_code=409, detail="Follow-up question is not linked to this interview.")

    answer = db.scalar(
        select(Answer)
        .where(Answer.question_id == question.id, Answer.transcript_text == request.answer)
        .order_by(Answer.id.desc())
        .limit(1)
        .with_for_update()
    )
    now = datetime.now(timezone.utc)
    if answer and answer.evaluation_json and "technical_correctness" in answer.evaluation_json:
        return AnswerOutput(
            id=answer.id,
            question_id=question.id,
            evaluation=answer.evaluation_json,
            evaluation_status="completed",
            follow_up_question=_follow_up_for_answer(db, answer),
        )
    if answer and answer.evaluation_json:
        # Preserve historical phrase coverage before using the semantic evaluation slot.
        answer.legacy_evaluation_json = answer.evaluation_json
        answer.evaluation_json = None
    if answer and answer.evaluation_status == "evaluating" and answer.evaluation_started_at:
        started = answer.evaluation_started_at
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        elapsed = (now - started).total_seconds()
        if elapsed < settings.answer_evaluation_lease_seconds:
            return AnswerOutput(
                id=answer.id,
                question_id=question.id,
                evaluation=None,
                evaluation_status="in_progress",
                message="The saved answer is already being evaluated.",
            )

    if answer is None:
        answer = Answer(question_id=question.id, transcript_text=request.answer)
        db.add(answer)
    answer.evaluation_status = "evaluating"
    answer.evaluation_started_at = now
    try:
        db.commit()
        db.refresh(answer)
    except SQLAlchemyError as error:
        db.rollback()
        logger.error("Answer persistence failed (%s)", type(error).__name__)
        raise HTTPException(status_code=503, detail="The answer could not be stored.") from error

    if not request.answer:
        result = _empty_answer_evaluation()
    else:
        scoped_profile = _scoped_evaluation_profile(profile, question)
        job_citations = [
            item for item in (question.supporting_facts or [])
            if isinstance(item, dict) and item.get("source") in {"job_role", "job_description"}
        ]
        evaluation_context = {
            "session_id": interview.id,
            "question_id": question.id,
            "question": question.question_text,
            "original_question": original_question.question_text if original_question else question.question_text,
            "category": question.category,
            "difficulty": question.difficulty,
            "related_skills": question.expected_concepts or [],
            **scoped_profile,
            "supporting_facts": question.supporting_facts or [],
            "grounding_type": question.grounding_type or "legacy",
            "target_job_role": interview.job_role,
            "job_description": (
                "\n".join(item["fact"] for item in job_citations if item.get("source") == "job_description")
                if any(item.get("source") == "job_description" for item in job_citations)
                else interview.job_description if question.grounding_type in {None, "legacy"}
                else None
            ),
            "candidate_answer": request.answer,
            "is_followup_question": question.is_followup,
        }
        try:
            result = await provider.evaluate_answer(evaluation_context)
        except AIProviderError as error:
            answer.evaluation_status = "unavailable"
            answer.evaluation_started_at = None
            try:
                db.commit()
            except SQLAlchemyError as persistence_error:
                db.rollback()
                logger.error("Answer evaluation status persistence failed (%s)", type(persistence_error).__name__)
            logger.warning("Semantic answer evaluation unavailable provider=%s error_type=%s", provider.name, type(error).__name__)
            return AnswerOutput(
                id=answer.id,
                question_id=question.id,
                evaluation=None,
                evaluation_status="unavailable",
                message=_evaluation_failure_message(error),
            )
        except Exception as error:
            answer.evaluation_status = "unavailable"
            answer.evaluation_started_at = None
            try:
                db.commit()
            except SQLAlchemyError as persistence_error:
                db.rollback()
                logger.error("Answer evaluation status persistence failed (%s)", type(persistence_error).__name__)
            logger.error("Semantic answer evaluator failed provider=%s error_type=%s", provider.name, type(error).__name__)
            return AnswerOutput(
                id=answer.id,
                question_id=question.id,
                evaluation=None,
                evaluation_status="unavailable",
                message="The answer was saved, but semantic evaluation failed. You can retry later.",
            )

    followup = None
    if (
        result.follow_up_recommended
        and result.follow_up_question
        and _followup_preserves_grounding(result.follow_up_question, question)
    ):
        parent_id = question.parent_question_id or question.id
        # Serialize child creation so concurrent distinct submissions respect the cap.
        db.scalar(
            select(QuestionAsked.id)
            .where(QuestionAsked.id == parent_id)
            .with_for_update()
        )
        existing_followups = db.scalar(
            select(func.count()).select_from(QuestionAsked).where(
                QuestionAsked.parent_question_id == parent_id,
                QuestionAsked.session_id == interview.id,
                QuestionAsked.is_followup.is_(True),
            )
        ) or 0
        if (
            not question.is_followup
            and settings.max_follow_ups_per_question > 0
            and existing_followups < settings.max_follow_ups_per_question
        ):
            followup = QuestionAsked(
                session_id=interview.id,
                question_text=result.follow_up_question.strip(),
                expected_concepts=question.expected_concepts or [],
                difficulty=question.difficulty,
                category=question.category,
                supporting_facts=question.supporting_facts or [],
                grounding_type=question.grounding_type or "legacy",
                is_followup=True,
                parent_question_id=question.id,
            )
            db.add(followup)
        else:
            result = result.model_copy(update={"follow_up_recommended": False, "follow_up_question": None})

    answer.evaluation_json = result.model_dump(mode="json")
    answer.evaluation_status = "completed"
    answer.evaluation_started_at = None
    try:
        db.commit()
        db.refresh(answer)
        if followup:
            db.refresh(followup)
    except SQLAlchemyError as error:
        db.rollback()
        logger.error("Semantic evaluation persistence failed (%s)", type(error).__name__)
        return AnswerOutput(
            id=answer.id,
            question_id=question.id,
            evaluation=None,
            evaluation_status="unavailable",
            message="The answer was saved, but its evaluation could not be stored. Retry later.",
        )
    followup_payload = (
        {"id": followup.id, "question": followup.question_text, "is_followup": True}
        if followup else None
    )
    return AnswerOutput(
        id=answer.id,
        question_id=question.id,
        evaluation=result.model_dump(mode="json"),
        evaluation_status="completed",
        follow_up_question=followup_payload,
    )


_REPORT_DIMENSIONS = (
    "technical_correctness",
    "conceptual_understanding",
    "relevance",
    "completeness",
    "practical_application",
    "communication_clarity",
)


def _valid_semantic_evaluation(evaluation: object) -> dict[str, object] | None:
    if not isinstance(evaluation, dict):
        return None
    scores = [evaluation.get(key) for key in _REPORT_DIMENSIONS]
    overall = evaluation.get("overall_score")
    if (
        any(not isinstance(score, (int, float)) or isinstance(score, bool) or not 0 <= score <= 10 for score in scores)
        or not isinstance(overall, (int, float))
        or isinstance(overall, bool)
        or not 0 <= overall <= 10
    ):
        return None
    return evaluation


def _report_response(report: FinalReport) -> dict[str, object]:
    return {
        "id": report.id,
        "session_id": report.session_id,
        "overall_score": report.overall_score,
        "summary": report.summary_json,
        "generated_at": report.generated_at.isoformat() if report.generated_at else None,
    }


@app.post("/interview/{session_id}/complete", tags=["interview"])
def complete_interview(
    session_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, object]:
    """Complete once all primary answers are saved, then persist an honest aggregate report."""
    interview = db.scalar(
        select(InterviewSession)
        .join(Candidate, Candidate.id == InterviewSession.candidate_id)
        .where(InterviewSession.id == session_id, Candidate.owner_user_id == user.id)
        .with_for_update()
    )
    if not interview:
        raise HTTPException(status_code=404, detail="Interview session not found.")

    existing_report = db.scalar(select(FinalReport).where(FinalReport.session_id == session_id))
    if interview.status == "completed" and existing_report:
        return _report_response(existing_report)

    primary_questions = db.scalars(
        select(QuestionAsked)
        .where(QuestionAsked.session_id == session_id, QuestionAsked.is_followup.is_(False))
        .order_by(QuestionAsked.id)
    ).all()
    if not primary_questions:
        raise HTTPException(status_code=409, detail="An interview without primary questions cannot be completed.")

    answers = db.scalars(
        select(Answer)
        .join(QuestionAsked)
        .where(QuestionAsked.session_id == session_id)
        .order_by(Answer.id)
    ).all()
    latest_answers: dict[int, Answer] = {}
    for answer in answers:
        latest_answers[answer.question_id] = answer

    missing_question_ids = [question.id for question in primary_questions if question.id not in latest_answers]
    if missing_question_ids:
        raise HTTPException(
            status_code=409,
            detail="Save an answer for every primary question before completing the interview.",
        )
    if any(_answer_evaluation_status(answer) == "in_progress" for answer in latest_answers.values()):
        raise HTTPException(status_code=409, detail="Wait for pending answer submissions to finish before completing.")

    question_results: list[dict[str, object]] = []
    semantic_evaluations: list[dict[str, object]] = []
    for question in primary_questions:
        answer = latest_answers[question.id]
        evaluation = _valid_semantic_evaluation(answer.evaluation_json)
        if evaluation is not None:
            semantic_evaluations.append(evaluation)
        question_results.append({
            "question_id": question.id,
            "answer_id": answer.id,
            "category": question.category,
            "difficulty": question.difficulty,
            "grounding_type": question.grounding_type or "legacy",
            "supporting_facts": question.supporting_facts or [],
            "evaluation_status": _answer_evaluation_status(answer),
            "evaluation": evaluation,
        })

    overall_score = (
        round(sum(float(item["overall_score"]) for item in semantic_evaluations) / len(semantic_evaluations), 1)
        if semantic_evaluations else None
    )
    dimension_scores = {
        dimension: round(
            sum(float(item[dimension]) for item in semantic_evaluations) / len(semantic_evaluations), 1
        )
        for dimension in _REPORT_DIMENSIONS
    } if semantic_evaluations else None
    primary_ids = [question.id for question in primary_questions]
    followup_questions = db.scalars(select(QuestionAsked).where(
        QuestionAsked.session_id == session_id,
        QuestionAsked.is_followup.is_(True),
        QuestionAsked.parent_question_id.in_(primary_ids),
    ).order_by(QuestionAsked.id)).all()
    followup_results = []
    for question in followup_questions:
        answer = latest_answers.get(question.id)
        evaluation = _valid_semantic_evaluation(answer.evaluation_json) if answer else None
        followup_results.append({
            "question_id": question.id,
            "parent_question_id": question.parent_question_id,
            "answer_id": answer.id if answer else None,
            "category": question.category,
            "difficulty": question.difficulty,
            "evaluation_status": _answer_evaluation_status(answer) if answer else "unanswered",
            "evaluation": evaluation,
        })
    summary = {
        "primary_question_count": len(primary_questions),
        "primary_answered_count": len(primary_questions),
        "semantic_evaluation_count": len(semantic_evaluations),
        "evaluation_unavailable_count": len(primary_questions) - len(semantic_evaluations),
        "follow_up_question_count": len(followup_results),
        "follow_up_answer_count": sum(item["answer_id"] is not None for item in followup_results),
        "follow_up_evaluation_count": sum(item["evaluation"] is not None for item in followup_results),
        "overall_score": overall_score,
        "dimension_scores": dimension_scores,
        "question_results": question_results,
        "follow_up_results": followup_results,
        "scoring_note": (
            "Overall score is the mean of available primary-question semantic scores. "
            "Unavailable evaluations are omitted; no score is reported when none are available."
        ),
    }
    interview.status = "completed"
    interview.ended_at = interview.ended_at or datetime.now(timezone.utc)
    report = existing_report or FinalReport(session_id=session_id)
    report.overall_score = overall_score
    report.summary_json = summary
    db.add(report)
    try:
        db.commit()
        db.refresh(report)
    except SQLAlchemyError as error:
        db.rollback()
        logger.error("Interview completion persistence failed (%s)", type(error).__name__)
        raise HTTPException(status_code=503, detail="The interview could not be completed. Please retry.") from error
    return _report_response(report)


@app.get("/interview/{session_id}/report", tags=["reports"])
def get_interview_report(
    session_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, object]:
    interview = _owned_session(db, user, session_id)
    if interview.status != "completed":
        raise HTTPException(status_code=409, detail="Complete the interview before viewing its report.")
    report = db.scalar(select(FinalReport).where(FinalReport.session_id == session_id))
    if not report:
        raise HTTPException(status_code=404, detail="Interview report was not found.")
    return _report_response(report)
