"""initial schema and RLS policies

Revision ID: 0001_initial_schema_and_rls
Revises:
Create Date: 2026-12-28 19:20:00

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_schema_and_rls"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "profiles",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("full_name", sa.Text(), nullable=True),
        sa.Column("avatar_url", sa.Text(), nullable=True),
        sa.Column("auth_provider", sa.Text(), nullable=False, server_default=sa.text("'google'")),
        sa.Column("storage_used_bytes", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "signup_cycle_anchor",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "last_login_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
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
        sa.UniqueConstraint("email", name="uq_profiles_email"),
        sa.CheckConstraint("storage_used_bytes >= 0", name="ck_profiles_storage_non_negative"),
    )
    op.create_index("ix_profiles_email", "profiles", ["email"], unique=True)

    # Link profiles.id to Supabase auth.users(id) when running inside Supabase PostgreSQL
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM information_schema.tables
                WHERE table_schema = 'auth' AND table_name = 'users'
            ) THEN
                ALTER TABLE profiles
                ADD CONSTRAINT fk_profiles_auth_user
                FOREIGN KEY (id) REFERENCES auth.users(id) ON DELETE CASCADE;
            END IF;
        END $$;
        """
    )

    op.create_table(
        "user_roles",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("role", sa.Text(), nullable=False, server_default=sa.text("'user'")),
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
        sa.UniqueConstraint("user_id", "role", name="uq_user_roles_user_role"),
        sa.CheckConstraint("role IN ('user', 'admin')", name="ck_user_roles_valid_role"),
    )
    op.create_index("ix_user_roles_user_id", "user_roles", ["user_id"])

    op.create_table(
        "credit_wallets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("wallet_type", sa.Text(), nullable=False),
        sa.Column("balance", sa.Integer(), nullable=False, server_default=sa.text("20")),
        sa.Column("daily_allowance", sa.Integer(), nullable=False, server_default=sa.text("20")),
        sa.Column(
            "cycle_started_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("next_reset_at", sa.DateTime(timezone=True), nullable=False),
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
        sa.UniqueConstraint("user_id", "wallet_type", name="uq_credit_wallets_user_type"),
        sa.CheckConstraint("wallet_type IN ('video', 'image')", name="ck_credit_wallets_type"),
        sa.CheckConstraint("balance >= 0", name="ck_credit_wallets_balance_non_negative"),
        sa.CheckConstraint("daily_allowance > 0", name="ck_credit_wallets_allowance_positive"),
    )
    op.create_index("ix_credit_wallets_user_type", "credit_wallets", ["user_id", "wallet_type"])
    op.create_index("ix_credit_wallets_next_reset_at", "credit_wallets", ["next_reset_at"])

    op.create_table(
        "projects",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.text("false")),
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
    )
    op.create_index("ix_projects_user_id", "projects", ["user_id"])
    op.create_index(
        "uq_projects_one_default_per_user",
        "projects",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("is_default = true"),
    )

    op.create_table(
        "generation_jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("job_type", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("original_prompt", sa.Text(), nullable=False),
        sa.Column("normalized_prompt", sa.Text(), nullable=True),
        sa.Column("negative_prompt", sa.Text(), nullable=True),
        sa.Column("detected_language", sa.Text(), nullable=True),
        sa.Column("provider_name", sa.Text(), nullable=True),
        sa.Column("model_name", sa.Text(), nullable=True),
        sa.Column(
            "settings_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("credit_cost", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("refunded", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("idempotency_key", sa.Text(), nullable=True),
        sa.Column("provider_job_id", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.UniqueConstraint("idempotency_key", name="uq_generation_jobs_idempotency_key"),
        sa.CheckConstraint(
            "job_type IN ('text_to_image', 'image_to_image', 'text_to_video', 'image_to_video')",
            name="ck_generation_jobs_type",
        ),
        sa.CheckConstraint(
            "status IN ('preparing_prompt', 'waiting_in_queue', 'generating', 'saving', 'completed', 'failed', 'cancelled')",
            name="ck_generation_jobs_status",
        ),
        sa.CheckConstraint("credit_cost >= 0", name="ck_generation_jobs_cost_non_negative"),
        sa.CheckConstraint(
            "duration_ms IS NULL OR duration_ms >= 0",
            name="ck_generation_jobs_duration_valid",
        ),
    )
    op.create_index("ix_generation_jobs_user_created", "generation_jobs", ["user_id", "created_at"])
    op.create_index("ix_generation_jobs_status", "generation_jobs", ["status"])
    op.create_index("ix_generation_jobs_project_id", "generation_jobs", ["project_id"])

    op.create_table(
        "credit_ledger",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "wallet_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("credit_wallets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("wallet_type", sa.Text(), nullable=False),
        sa.Column("entry_type", sa.Text(), nullable=False),
        sa.Column("amount_delta", sa.Integer(), nullable=False),
        sa.Column("balance_after", sa.Integer(), nullable=False),
        sa.Column(
            "job_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("generation_jobs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("idempotency_key", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("metadata_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("idempotency_key", name="uq_credit_ledger_idempotency_key"),
        sa.CheckConstraint("wallet_type IN ('video', 'image')", name="ck_credit_ledger_wallet_type"),
        sa.CheckConstraint(
            "entry_type IN ('signup_grant', 'daily_reset', 'reserve', 'refund', 'admin_adjustment')",
            name="ck_credit_ledger_entry_type",
        ),
        sa.CheckConstraint("balance_after >= 0", name="ck_credit_ledger_balance_non_negative"),
    )
    op.create_index("ix_credit_ledger_user_created", "credit_ledger", ["user_id", "created_at"])
    op.create_index("ix_credit_ledger_wallet_id", "credit_ledger", ["wallet_id"])
    op.create_index("ix_credit_ledger_job_id", "credit_ledger", ["job_id"])

    op.create_table(
        "media_assets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "job_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("generation_jobs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("media_type", sa.Text(), nullable=False),
        sa.Column("storage_bucket", sa.Text(), nullable=False),
        sa.Column("storage_path", sa.Text(), nullable=False),
        sa.Column("mime_type", sa.Text(), nullable=False),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("duration_seconds", sa.Float(), nullable=True),
        sa.Column("aspect_ratio", sa.Text(), nullable=True),
        sa.Column("prompt_snapshot", sa.Text(), nullable=False),
        sa.Column(
            "settings_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("is_reported", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("report_reason", sa.Text(), nullable=True),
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
        sa.UniqueConstraint("storage_path", name="uq_media_assets_storage_path"),
        sa.CheckConstraint("media_type IN ('image', 'video')", name="ck_media_assets_type"),
        sa.CheckConstraint("file_size_bytes >= 0", name="ck_media_assets_size_non_negative"),
    )
    op.create_index("ix_media_assets_user_created", "media_assets", ["user_id", "created_at"])
    op.create_index("ix_media_assets_project_id", "media_assets", ["project_id"])
    op.create_index("ix_media_assets_type", "media_assets", ["media_type"])

    op.create_table(
        "project_clips",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "media_asset_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("media_assets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("trim_start_seconds", sa.Float(), nullable=False, server_default=sa.text("0")),
        sa.Column("trim_end_seconds", sa.Float(), nullable=True),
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
        sa.UniqueConstraint("project_id", "position", name="uq_project_clips_project_position"),
        sa.CheckConstraint("position >= 0", name="ck_project_clips_position_non_negative"),
        sa.CheckConstraint(
            "trim_start_seconds >= 0", name="ck_project_clips_trim_start_non_negative"
        ),
        sa.CheckConstraint(
            "trim_end_seconds IS NULL OR trim_end_seconds >= trim_start_seconds",
            name="ck_project_clips_trim_end_valid",
        ),
    )
    op.create_index("ix_project_clips_project_id", "project_clips", ["project_id"])
    op.create_index("ix_project_clips_user_id", "project_clips", ["user_id"])
    op.create_index("ix_project_clips_media_asset_id", "project_clips", ["media_asset_id"])

    op.create_table(
        "provider_configs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("provider_key", sa.Text(), nullable=False),
        sa.Column("provider_kind", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("model_identifier", sa.Text(), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("max_concurrency", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False, server_default=sa.text("180")),
        sa.Column(
            "capabilities_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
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
        sa.UniqueConstraint("provider_key", name="uq_provider_configs_key"),
        sa.CheckConstraint(
            "provider_kind IN ('image', 'video', 'moderation', 'prompt')",
            name="ck_provider_configs_kind",
        ),
        sa.CheckConstraint("max_concurrency >= 1", name="ck_provider_configs_concurrency_positive"),
        sa.CheckConstraint("timeout_seconds >= 10", name="ck_provider_configs_timeout_valid"),
    )

    op.create_table(
        "pricing_settings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("setting_key", sa.Text(), nullable=False),
        sa.Column("media_type", sa.Text(), nullable=False),
        sa.Column("credit_cost", sa.Integer(), nullable=False),
        sa.Column(
            "spec_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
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
        sa.UniqueConstraint("setting_key", name="uq_pricing_settings_key"),
        sa.CheckConstraint("media_type IN ('video', 'image')", name="ck_pricing_settings_media_type"),
        sa.CheckConstraint("credit_cost >= 0", name="ck_pricing_settings_cost_non_negative"),
    )

    op.create_table(
        "system_settings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("setting_key", sa.Text(), nullable=False),
        sa.Column(
            "value_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("description", sa.Text(), nullable=True),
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
        sa.UniqueConstraint("setting_key", name="uq_system_settings_key"),
    )

    # Enable Row Level Security on all tables
    for table_name in (
        "profiles",
        "user_roles",
        "credit_wallets",
        "credit_ledger",
        "projects",
        "generation_jobs",
        "media_assets",
        "project_clips",
        "provider_configs",
        "pricing_settings",
        "system_settings",
    ):
        op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY;")

    # Apply Supabase auth.uid() policies when auth schema is available
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'auth') THEN
                CREATE POLICY profiles_select_own ON profiles
                    FOR SELECT TO authenticated
                    USING ((select auth.uid()) = id);
                CREATE POLICY profiles_update_own ON profiles
                    FOR UPDATE TO authenticated
                    USING ((select auth.uid()) = id)
                    WITH CHECK ((select auth.uid()) = id);

                CREATE POLICY user_roles_select_own ON user_roles
                    FOR SELECT TO authenticated
                    USING ((select auth.uid()) = user_id);

                CREATE POLICY credit_wallets_select_own ON credit_wallets
                    FOR SELECT TO authenticated
                    USING ((select auth.uid()) = user_id);

                CREATE POLICY credit_ledger_select_own ON credit_ledger
                    FOR SELECT TO authenticated
                    USING ((select auth.uid()) = user_id);

                CREATE POLICY projects_select_own ON projects
                    FOR SELECT TO authenticated
                    USING ((select auth.uid()) = user_id);
                CREATE POLICY projects_insert_own ON projects
                    FOR INSERT TO authenticated
                    WITH CHECK ((select auth.uid()) = user_id);
                CREATE POLICY projects_update_own ON projects
                    FOR UPDATE TO authenticated
                    USING ((select auth.uid()) = user_id)
                    WITH CHECK ((select auth.uid()) = user_id);
                CREATE POLICY projects_delete_own ON projects
                    FOR DELETE TO authenticated
                    USING ((select auth.uid()) = user_id);

                CREATE POLICY generation_jobs_select_own ON generation_jobs
                    FOR SELECT TO authenticated
                    USING ((select auth.uid()) = user_id);

                CREATE POLICY media_assets_select_own ON media_assets
                    FOR SELECT TO authenticated
                    USING ((select auth.uid()) = user_id);
                CREATE POLICY media_assets_delete_own ON media_assets
                    FOR DELETE TO authenticated
                    USING ((select auth.uid()) = user_id);

                CREATE POLICY project_clips_select_own ON project_clips
                    FOR SELECT TO authenticated
                    USING ((select auth.uid()) = user_id);
                CREATE POLICY project_clips_insert_own ON project_clips
                    FOR INSERT TO authenticated
                    WITH CHECK (
                        (select auth.uid()) = user_id
                        AND EXISTS (
                            SELECT 1 FROM projects p
                            WHERE p.id = project_id AND p.user_id = (select auth.uid())
                        )
                        AND EXISTS (
                            SELECT 1 FROM media_assets m
                            WHERE m.id = media_asset_id AND m.user_id = (select auth.uid())
                        )
                    );
                CREATE POLICY project_clips_update_own ON project_clips
                    FOR UPDATE TO authenticated
                    USING ((select auth.uid()) = user_id)
                    WITH CHECK ((select auth.uid()) = user_id);
                CREATE POLICY project_clips_delete_own ON project_clips
                    FOR DELETE TO authenticated
                    USING ((select auth.uid()) = user_id);

                CREATE POLICY pricing_settings_select_authenticated ON pricing_settings
                    FOR SELECT TO authenticated
                    USING (true);
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    for table_name in (
        "system_settings",
        "pricing_settings",
        "provider_configs",
        "project_clips",
        "media_assets",
        "credit_ledger",
        "generation_jobs",
        "projects",
        "credit_wallets",
        "user_roles",
        "profiles",
    ):
        op.drop_table(table_name)
