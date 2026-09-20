"""Create the Phase 1 interview schema."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "candidates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("resume_file_path", sa.String(length=1024)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "resume_profiles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("candidate_id", sa.Integer(), sa.ForeignKey("candidates.id"), nullable=False, unique=True),
        sa.Column("skills", postgresql.JSON(astext_type=sa.Text()), nullable=False),
        sa.Column("experience_years", sa.Float()),
        sa.Column("projects", postgresql.JSON(astext_type=sa.Text()), nullable=False),
        sa.Column("domain_tags", postgresql.JSON(astext_type=sa.Text()), nullable=False),
    )
    op.create_table(
        "interview_sessions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("candidate_id", sa.Integer(), sa.ForeignKey("candidates.id"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(length=32), nullable=False),
    )
    op.create_table(
        "questions_asked",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("session_id", sa.Integer(), sa.ForeignKey("interview_sessions.id"), nullable=False),
        sa.Column("question_text", sa.Text(), nullable=False),
        sa.Column("expected_concepts", postgresql.JSON(astext_type=sa.Text()), nullable=False),
        sa.Column("difficulty", sa.String(length=16), nullable=False),
        sa.Column("is_followup", sa.Boolean(), nullable=False),
        sa.Column("parent_question_id", sa.Integer(), sa.ForeignKey("questions_asked.id")),
        sa.Column("asked_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "answers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("question_id", sa.Integer(), sa.ForeignKey("questions_asked.id"), nullable=False),
        sa.Column("transcript_text", sa.Text(), nullable=False),
        sa.Column("completeness_score", sa.Float()),
        sa.Column("uncertainty", sa.Float()),
        sa.Column("decision", sa.String(length=32)),
        sa.Column("answered_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "violations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("session_id", sa.Integer(), sa.ForeignKey("interview_sessions.id"), nullable=False),
        sa.Column("violation_type", sa.String(length=64), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "final_reports",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("session_id", sa.Integer(), sa.ForeignKey("interview_sessions.id"), nullable=False, unique=True),
        sa.Column("overall_score", sa.Float()),
        sa.Column("summary_json", postgresql.JSON(astext_type=sa.Text()), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("final_reports")
    op.drop_table("violations")
    op.drop_table("answers")
    op.drop_table("questions_asked")
    op.drop_table("interview_sessions")
    op.drop_table("resume_profiles")
    op.drop_table("candidates")
