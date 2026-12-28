"""seed default pricing, provider configs, and system settings

Revision ID: 0002_seed_default_settings
Revises: 0001_initial_schema_and_rls
Create Date: 2026-12-28 19:22:00

"""

from typing import Sequence, Union

from alembic import op

revision: str = "0002_seed_default_settings"
down_revision: Union[str, Sequence[str], None] = "0001_initial_schema_and_rls"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO pricing_settings (id, setting_key, media_type, credit_cost, spec_json, is_active)
        VALUES
            ('11111111-1111-4111-8111-111111111101', 'video_4s_480p', 'video', 10, '{"duration_seconds": 4, "resolution": "480p"}', true),
            ('11111111-1111-4111-8111-111111111102', 'video_4s_720p', 'video', 20, '{"duration_seconds": 4, "resolution": "720p"}', true),
            ('11111111-1111-4111-8111-111111111103', 'video_6s_480p', 'video', 15, '{"duration_seconds": 6, "resolution": "480p"}', true),
            ('11111111-1111-4111-8111-111111111104', 'video_6s_720p', 'video', 30, '{"duration_seconds": 6, "resolution": "720p"}', true),
            ('11111111-1111-4111-8111-111111111105', 'video_8s_480p', 'video', 20, '{"duration_seconds": 8, "resolution": "480p"}', true),
            ('11111111-1111-4111-8111-111111111106', 'video_8s_720p', 'video', 40, '{"duration_seconds": 8, "resolution": "720p"}', true),
            ('11111111-1111-4111-8111-111111111107', 'image_standard', 'image', 5, '{"quality": "standard"}', true),
            ('11111111-1111-4111-8111-111111111108', 'image_high_quality', 'image', 10, '{"quality": "high_quality"}', true),
            ('11111111-1111-4111-8111-111111111109', 'image_standard_editing', 'image', 5, '{"quality": "standard_editing"}', true)
        ON CONFLICT (setting_key) DO NOTHING;
        """
    )

    op.execute(
        """
        INSERT INTO system_settings (id, setting_key, value_json, description)
        VALUES
            ('22222222-2222-4222-8222-222222222201', 'daily_image_generation_limit', '{"limit": 100}', 'App-wide daily image generation cap protecting Cloudflare 10k Neurons/day free tier'),
            ('22222222-2222-4222-8222-222222222202', 'daily_video_generation_limit', '{"limit": 5}', 'App-wide daily video generation cap protecting HF ZeroGPU 300s/day free tier'),
            ('22222222-2222-4222-8222-222222222203', 'per_user_storage_cap_bytes', '{"limit_bytes": 52428800}', '50 MB per-user private storage cap protecting Supabase 1 GB free bucket'),
            ('22222222-2222-4222-8222-222222222204', 'max_upload_file_bytes', '{"limit_bytes": 10485760}', '10 MB maximum upload size per reference file')
        ON CONFLICT (setting_key) DO NOTHING;
        """
    )

    op.execute(
        """
        INSERT INTO provider_configs (id, provider_key, provider_kind, display_name, model_identifier, is_enabled, max_concurrency, timeout_seconds, capabilities_json)
        VALUES
            ('33333333-3333-4333-8333-333333333301', 'cloudflare_flux_1_schnell', 'image', 'Cloudflare Workers AI FLUX.1 schnell', '@cf/black-forest-labs/flux-1-schnell', true, 2, 90, '{"supports_custom_dimensions": false, "max_steps": 8}'),
            ('33333333-3333-4333-8333-333333333302', 'huggingface_wan_zerogpu', 'video', 'Hugging Face ZeroGPU (Wan)', 'pending-live-verification', false, 1, 240, '{"verified": false}')
        ON CONFLICT (provider_key) DO NOTHING;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DELETE FROM pricing_settings WHERE setting_key IN (
            'video_4s_480p', 'video_4s_720p', 'video_6s_480p', 'video_6s_720p',
            'video_8s_480p', 'video_8s_720p', 'image_standard', 'image_high_quality', 'image_standard_editing'
        );
        DELETE FROM system_settings WHERE setting_key IN (
            'daily_image_generation_limit', 'daily_video_generation_limit',
            'per_user_storage_cap_bytes', 'max_upload_file_bytes'
        );
        DELETE FROM provider_configs WHERE provider_key IN (
            'cloudflare_flux_1_schnell', 'huggingface_wan_zerogpu'
        );
        """
    )
