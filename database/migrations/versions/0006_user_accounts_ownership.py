"""Add user accounts, revocable sessions, and nullable candidate ownership."""

from alembic import op
import sqlalchemy as sa

revision = "0006_user_accounts_ownership"
down_revision = "0005_question_grounding"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("full_name", sa.String(length=120), nullable=False),
        sa.Column("password_hash", sa.String(length=512), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=False)
    op.create_table(
        "user_sessions",
        sa.Column("token_hash", sa.String(length=64), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_user_sessions_user_id", "user_sessions", ["user_id"])
    op.create_index("ix_user_sessions_expires_at", "user_sessions", ["expires_at"])

    # NULL intentionally preserves all pre-auth candidates as unclaimed legacy data.
    op.add_column("candidates", sa.Column("owner_user_id", sa.Integer(), nullable=True))
    op.add_column("candidates", sa.Column("email", sa.String(length=320), nullable=True))
    op.add_column("candidates", sa.Column("phone", sa.String(length=40), nullable=True))
    op.add_column("candidates", sa.Column("resume_filename", sa.String(length=255), nullable=True))
    op.create_foreign_key(
        "fk_candidates_owner_user_id_users",
        "candidates",
        "users",
        ["owner_user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_candidates_owner_user_id", "candidates", ["owner_user_id"])
    op.add_column("resume_profiles", sa.Column("extracted_data", sa.JSON(), nullable=True))
    op.add_column("resume_profiles", sa.Column("edited_fields", sa.JSON(), nullable=False, server_default="[]"))


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only after rollout: downgrading would discard account/session data or ownership."
    )
