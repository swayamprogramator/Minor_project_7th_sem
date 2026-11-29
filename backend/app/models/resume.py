"""Candidate and extracted resume profile models."""

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Candidate(Base):
    """A candidate and the location of their uploaded resume."""

    __tablename__ = "candidates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    owner_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    resume_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    resume_file_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resume_profile: Mapped["ResumeProfile | None"] = relationship(back_populates="candidate")
    sessions: Mapped[list["InterviewSession"]] = relationship(back_populates="candidate")


class ResumeProfile(Base):
    """Normalized skills and project data extracted from a resume."""

    __tablename__ = "resume_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"), unique=True)
    skills: Mapped[list[Any]] = mapped_column(JSON, default=list)
    experience_years: Mapped[float | None] = mapped_column(nullable=True)
    experience: Mapped[list[Any]] = mapped_column(JSON, default=list)
    education: Mapped[list[Any]] = mapped_column(JSON, default=list)
    projects: Mapped[list[Any]] = mapped_column(JSON, default=list)
    domain_tags: Mapped[list[Any]] = mapped_column(JSON, default=list)
    extracted_data: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    edited_fields: Mapped[list[Any]] = mapped_column(JSON, default=list)
    candidate: Mapped[Candidate] = relationship(back_populates="resume_profile")
