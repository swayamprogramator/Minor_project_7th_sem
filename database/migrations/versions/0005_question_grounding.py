"""Persist verifiable source citations for generated questions."""

from alembic import op
import sqlalchemy as sa

revision = "0005_question_grounding"
down_revision = "0004_semantic_answer_eval"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "questions_asked",
        sa.Column("supporting_facts", sa.JSON(), nullable=True),
    )
    op.add_column(
        "questions_asked",
        sa.Column("grounding_type", sa.String(length=32), nullable=True),
    )
    op.execute("UPDATE questions_asked SET supporting_facts = '[]' WHERE supporting_facts IS NULL")
    op.execute("UPDATE questions_asked SET grounding_type = 'legacy' WHERE grounding_type IS NULL")
    op.alter_column("questions_asked", "supporting_facts", nullable=False, server_default="[]")
    op.alter_column("questions_asked", "grounding_type", nullable=False, server_default="legacy")


def downgrade() -> None:
    raise RuntimeError("This migration is forward-only to preserve question provenance and interview history.")
