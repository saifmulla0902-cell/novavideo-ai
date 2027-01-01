"""add user_provider_tokens table for encrypted BYOK and job BYOK flag

Revision ID: 0005_user_provider_tokens_byok
Revises: 0004_fast_video_and_limit
Create Date: 2027-01-01 17:15:00

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0005_user_provider_tokens_byok"
down_revision: Union[str, Sequence[str], None] = "0004_fast_video_and_limit"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "user_provider_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.Text(), nullable=False, server_default=sa.text("'huggingface'")),
        sa.Column("encrypted_token", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("user_id", "provider", name="uq_user_provider_tokens_user_provider"),
        sa.CheckConstraint(
            "provider IN ('huggingface')",
            name="ck_user_provider_tokens_provider",
        ),
    )
    op.create_index(
        "ix_user_provider_tokens_user_provider",
        "user_provider_tokens",
        ["user_id", "provider"],
    )

    op.add_column(
        "generation_jobs",
        sa.Column(
            "uses_personal_hf_token",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )

    op.execute("ALTER TABLE user_provider_tokens ENABLE ROW LEVEL SECURITY;")
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'auth') THEN
                CREATE POLICY user_provider_tokens_select_own ON user_provider_tokens
                    FOR SELECT TO authenticated
                    USING ((select auth.uid()) = user_id);
                CREATE POLICY user_provider_tokens_insert_own ON user_provider_tokens
                    FOR INSERT TO authenticated
                    WITH CHECK ((select auth.uid()) = user_id);
                CREATE POLICY user_provider_tokens_update_own ON user_provider_tokens
                    FOR UPDATE TO authenticated
                    USING ((select auth.uid()) = user_id)
                    WITH CHECK ((select auth.uid()) = user_id);
                CREATE POLICY user_provider_tokens_delete_own ON user_provider_tokens
                    FOR DELETE TO authenticated
                    USING ((select auth.uid()) = user_id);
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.drop_column("generation_jobs", "uses_personal_hf_token")
    op.drop_index("ix_user_provider_tokens_user_provider", table_name="user_provider_tokens")
    op.drop_table("user_provider_tokens")
