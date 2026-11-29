"""Store target context and semantic evaluation state."""

from alembic import op
import sqlalchemy as sa

revision = "0004_semantic_answer_eval"
down_revision = "0003_education_answer_eval"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("interview_sessions", sa.Column("job_role", sa.String(length=100), nullable=True))
    op.add_column("interview_sessions", sa.Column("job_description", sa.Text(), nullable=True))
    op.add_column("answers", sa.Column("evaluation_status", sa.String(length=16), nullable=True))
    op.add_column("answers", sa.Column("evaluation_started_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("answers", sa.Column("legacy_evaluation_json", sa.JSON(), nullable=True))


def downgrade() -> None:
    raise RuntimeError("This migration is forward-only to protect persisted answer history.")
