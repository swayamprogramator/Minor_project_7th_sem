"""Store extracted education and transparent answer evidence evaluation."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# Keep revision identifiers within Alembic's default version_num VARCHAR(32).
revision = "0003_education_answer_eval"
down_revision = "0002_add_experience_details"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "resume_profiles",
        sa.Column(
            "education",
            postgresql.JSON(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
    )
    op.alter_column("resume_profiles", "education", server_default=None)
    op.add_column("answers", sa.Column("evaluation_json", postgresql.JSON(astext_type=sa.Text())))
    op.add_column("questions_asked", sa.Column("category", sa.String(length=32)))


def downgrade() -> None:
    op.drop_column("answers", "evaluation_json")
    op.drop_column("questions_asked", "category")
    op.drop_column("resume_profiles", "education")
