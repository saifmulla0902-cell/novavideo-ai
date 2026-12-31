"""seed LTX-2.3 audio/720p/1024p_upscaled pricing options

Revision ID: 0003_seed_ltx_video_pricing
Revises: 0002_seed_default_settings
Create Date: 2026-12-31 18:30:00

"""

from typing import Sequence, Union

from alembic import op

revision: str = "0003_seed_ltx_video_pricing"
down_revision: Union[str, Sequence[str], None] = "0002_seed_default_settings"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO pricing_settings (id, setting_key, media_type, credit_cost, spec_json, is_active)
        VALUES
            ('11111111-1111-4111-8111-111111111109', 'image_standard_editing', 'image', 5, '{"quality": "standard_editing"}', true),
            ('11111111-1111-4111-8111-111111111110', 'video_4s_512p_audio', 'video', 15, '{"duration_seconds": 4, "resolution": "512p", "engine": "ltx", "audio": true}', true),
            ('11111111-1111-4111-8111-111111111111', 'video_4s_720p_audio', 'video', 20, '{"duration_seconds": 4, "resolution": "720p", "engine": "ltx", "audio": true}', true),
            ('11111111-1111-4111-8111-111111111112', 'video_4s_1024p_upscaled_audio', 'video', 20, '{"duration_seconds": 4, "resolution": "1024p_upscaled", "engine": "ltx", "audio": true}', true)
        ON CONFLICT (setting_key) DO NOTHING;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DELETE FROM pricing_settings WHERE setting_key IN (
            'video_4s_512p_audio',
            'video_4s_720p_audio',
            'video_4s_1024p_upscaled_audio'
        );
        """
    )
