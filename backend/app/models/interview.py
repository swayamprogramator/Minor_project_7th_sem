"""Interview session, question, and answer models."""

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class InterviewSession(Base):
    """Lifecycle state for one candidate interview."""

    __tablename__ = "interview_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="active")
    job_role: Mapped[str | None] = mapped_column(String(100), nullable=True)
    job_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    candidate: Mapped["Candidate"] = relationship(back_populates="sessions")
    questions: Mapped[list["QuestionAsked"]] = relationship(back_populates="session")
    violations: Mapped[list["Violation"]] = relationship(back_populates="session")


class QuestionAsked(Base):
    """A generated primary or follow-up question."""

    __tablename__ = "questions_asked"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("interview_sessions.id"))
    question_text: Mapped[str] = mapped_column(Text)
    expected_concepts: Mapped[list[Any]] = mapped_column(JSON, default=list)
    difficulty: Mapped[str] = mapped_column(String(16))
    category: Mapped[str | None] = mapped_column(String(32), nullable=True)
    supporting_facts: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    grounding_type: Mapped[str] = mapped_column(String(32), default="legacy", nullable=False)
    is_followup: Mapped[bool] = mapped_column(Boolean, default=False)
    parent_question_id: Mapped[int | None] = mapped_column(
        ForeignKey("questions_asked.id"), nullable=True
    )
    asked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    session: Mapped[InterviewSession] = relationship(back_populates="questions")
    answers: Mapped[list["Answer"]] = relationship(back_populates="question")
    parent_question: Mapped["QuestionAsked | None"] = relationship(
        back_populates="follow_ups", remote_side="QuestionAsked.id"
    )
    follow_ups: Mapped[list["QuestionAsked"]] = relationship(back_populates="parent_question")


class Answer(Base):
    """A transcript with semantic and preserved legacy evaluation data."""

    __tablename__ = "answers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions_asked.id"))
    transcript_text: Mapped[str] = mapped_column(Text)
    completeness_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    uncertainty: Mapped[float | None] = mapped_column(Float, nullable=True)
    decision: Mapped[str | None] = mapped_column(String(32), nullable=True)
    evaluation_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    legacy_evaluation_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    evaluation_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    evaluation_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    answered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    question: Mapped[QuestionAsked] = relationship(back_populates="answers")
