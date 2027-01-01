"""add fast 2s/3s video pricing options and raise default daily video limit to 15

Revision ID: 0004_fast_video_durations_and_limit
Revises: 0003_seed_ltx_video_pricing
Create Date: 2027-01-01 16:35:00

"""

from typing import Sequence, Union

from alembic import op

revision: str = "0004_fast_video_durations_and_limit"
down_revision: Union[str, Sequence[str], None] = "0003_seed_ltx_video_pricing"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO pricing_settings (id, setting_key, media_type, credit_cost, spec_json, is_active)
        VALUES
            ('11111111-1111-4111-8111-111111111113', 'video_3s_480p', 'video', 8, '{"duration_seconds": 3, "resolution": "480p"}', true),
            ('11111111-1111-4111-8111-111111111114', 'video_2s_512p_audio', 'video', 8, '{"duration_seconds": 2, "resolution": "512p", "engine": "ltx", "audio": true}', true),
            ('11111111-1111-4111-8111-111111111115', 'video_2s_720p_audio', 'video', 12, '{"duration_seconds": 2, "resolution": "720p", "engine": "ltx", "audio": true}', true),
            ('11111111-1111-4111-8111-111111111116', 'video_2s_1024p_upscaled_audio', 'video', 14, '{"duration_seconds": 2, "resolution": "1024p_upscaled", "engine": "ltx", "audio": true}', true),
            ('11111111-1111-4111-8111-111111111117', 'video_3s_512p_audio', 'video', 12, '{"duration_seconds": 3, "resolution": "512p", "engine": "ltx", "audio": true}', true),
            ('11111111-1111-4111-8111-111111111118', 'video_3s_720p_audio', 'video', 16, '{"duration_seconds": 3, "resolution": "720p", "engine": "ltx", "audio": true}', true),
            ('11111111-1111-4111-8111-111111111119', 'video_3s_1024p_upscaled_audio', 'video', 18, '{"duration_seconds": 3, "resolution": "1024p_upscaled", "engine": "ltx", "audio": true}', true)
        ON CONFLICT (setting_key) DO NOTHING;
        """
    )

    op.execute(
        """
        UPDATE system_settings
        SET value_json = '{"limit": 15}'::jsonb,
            description = 'App-wide daily video generation cap protecting HF ZeroGPU 300s/day free tier'
        WHERE setting_key = 'daily_video_generation_limit'
          AND COALESCE((value_json->>'limit')::int, 5) = 5;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DELETE FROM pricing_settings WHERE setting_key IN (
            'video_3s_480p',
            'video_2s_512p_audio',
            'video_2s_720p_audio',
            'video_2s_1024p_upscaled_audio',
            'video_3s_512p_audio',
            'video_3s_720p_audio',
            'video_3s_1024p_upscaled_audio'
        );
        """
    )
    op.execute(
        """
        UPDATE system_settings
        SET value_json = '{"limit": 5}'::jsonb
        WHERE setting_key = 'daily_video_generation_limit'
          AND COALESCE((value_json->>'limit')::int, 15) = 15;
        """
    )
