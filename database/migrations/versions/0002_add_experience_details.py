"""Store extracted work-experience details separately from projects."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002_add_experience_details"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "resume_profiles",
        sa.Column(
            "experience",
            postgresql.JSON(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
    )
    op.alter_column("resume_profiles", "experience", server_default=None)


def downgrade() -> None:
    op.drop_column("resume_profiles", "experience")
