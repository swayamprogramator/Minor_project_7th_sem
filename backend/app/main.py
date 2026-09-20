"""FastAPI application entry point for the interview orchestration backend."""

import os
import tempfile
from pathlib import Path

from fastapi import FastAPI
from fastapi import File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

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


@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    """Report whether the backend process is running."""
    return {"status": "ok", "service": "backend"}


@app.post("/resume/upload", response_model=ResumeUploadResponse, tags=["resume"])
async def upload_resume(file: UploadFile = File(...)) -> ResumeUploadResponse:
    """Parse one PDF or DOCX resume without yet persisting a candidate record."""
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

    return ResumeUploadResponse(filename=file.filename or "resume", **profile.to_dict())
