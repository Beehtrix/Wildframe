"""baseline: schema as created by the models before migrations were adopted

On an empty database `alembic upgrade head` builds exactly what
`Base.metadata.create_all` built. Databases created by create_all /
scripts/init_schemas.py already have this schema: `alembic stamp 0001`
(see docs/OPERATIONS.md).

Revision ID: 0001
Revises: 
Create Date: 2026-12-11 04:32:20.356392
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0001'
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('cdn_region',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('region_code', sa.String(length=10), nullable=False),
    sa.Column('region_name', sa.String(length=100), nullable=False),
    sa.Column('country', sa.String(length=100), nullable=False),
    sa.Column('latitude', sa.Float(), nullable=True),
    sa.Column('longitude', sa.Float(), nullable=True),
    sa.Column('cdn_provider', sa.String(length=100), nullable=False),
    sa.Column('edge_server_ips', postgresql.ARRAY(sa.String()), nullable=False),
    sa.Column('max_concurrent_streams', sa.Integer(), nullable=True),
    sa.Column('current_active_streams', sa.Integer(), nullable=True),
    sa.Column('bandwidth_capacity_gbps', sa.Float(), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('region_code')
    )
    op.create_table('content_maturity',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('maturity_rating', sa.String(length=20), nullable=False),
    sa.Column('min_age', sa.Integer(), nullable=False),
    sa.Column('requires_parental_consent', sa.Boolean(), nullable=False),
    sa.Column('purchase_restricted', sa.Boolean(), nullable=False),
    sa.Column('spending_limit_cents', sa.Integer(), nullable=True),
    sa.Column('screen_time_limit_minutes', sa.Integer(), nullable=True),
    sa.Column('bedtime_start', sa.String(length=5), nullable=True),
    sa.Column('bedtime_end', sa.String(length=5), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_maturity_rating', 'content_maturity', ['maturity_rating'], unique=False)
    op.create_index(op.f('ix_content_maturity_content_id'), 'content_maturity', ['content_id'], unique=True)
    op.create_index(op.f('ix_content_maturity_maturity_rating'), 'content_maturity', ['maturity_rating'], unique=False)
    op.create_table('download_session',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('episode_id', sa.UUID(), nullable=False),
    sa.Column('device_id', sa.String(length=255), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('resolution', sa.String(length=20), nullable=False),
    sa.Column('progress_percent', sa.Integer(), nullable=True),
    sa.Column('bytes_downloaded', sa.Integer(), nullable=True),
    sa.Column('total_bytes', sa.Integer(), nullable=False),
    sa.Column('started_at', sa.DateTime(), nullable=True),
    sa.Column('completed_at', sa.DateTime(), nullable=True),
    sa.Column('expires_at', sa.DateTime(), nullable=True),
    sa.Column('download_ttl_days', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_download_session_device_id'), 'download_session', ['device_id'], unique=False)
    op.create_index(op.f('ix_download_session_episode_id'), 'download_session', ['episode_id'], unique=False)
    op.create_index('ix_download_session_status', 'download_session', ['status'], unique=False)
    op.create_index('ix_download_session_user_device', 'download_session', ['user_id', 'device_id'], unique=False)
    op.create_index(op.f('ix_download_session_user_id'), 'download_session', ['user_id'], unique=False)
    op.create_table('drm_configs',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('fairplay_enabled', sa.Boolean(), nullable=False),
    sa.Column('widevine_enabled', sa.Boolean(), nullable=False),
    sa.Column('device_limit', sa.Integer(), nullable=False),
    sa.Column('expiry_hours', sa.Integer(), nullable=False),
    sa.Column('offline_allowed', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_drm_configs_content_id'), 'drm_configs', ['content_id'], unique=True)
    op.create_table('playback_session',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('episode_id', sa.UUID(), nullable=True),
    sa.Column('device_id', sa.String(length=255), nullable=False),
    sa.Column('status', sa.Enum('ACTIVE', 'PAUSED', 'COMPLETED', 'INTERRUPTED', name='playbacksessionstatus'), nullable=False),
    sa.Column('current_position_seconds', sa.Integer(), nullable=True),
    sa.Column('total_duration_seconds', sa.Integer(), nullable=False),
    sa.Column('protocol', sa.Enum('HLS', 'DASH', 'SMOOTH_STREAMING', name='deliveryprotocol'), nullable=False),
    sa.Column('resolution', sa.String(length=20), nullable=False),
    sa.Column('bitrate_kbps', sa.Integer(), nullable=False),
    sa.Column('estimated_bandwidth_kbps', sa.Integer(), nullable=True),
    sa.Column('buffer_health_seconds', sa.Float(), nullable=True),
    sa.Column('dropped_frames', sa.Integer(), nullable=True),
    sa.Column('stalls_count', sa.Integer(), nullable=True),
    sa.Column('subtitle_language', sa.String(length=10), nullable=True),
    sa.Column('audio_language', sa.String(length=10), nullable=True),
    sa.Column('audio_codec', sa.String(length=50), nullable=True),
    sa.Column('cdn_provider', sa.String(length=100), nullable=True),
    sa.Column('server_ip', sa.String(length=50), nullable=True),
    sa.Column('client_ip', sa.String(length=50), nullable=True),
    sa.Column('started_at', sa.DateTime(), nullable=False),
    sa.Column('last_activity_at', sa.DateTime(), nullable=False),
    sa.Column('ended_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_playback_session_content_id'), 'playback_session', ['content_id'], unique=False)
    op.create_index('ix_playback_session_device', 'playback_session', ['user_id', 'device_id'], unique=False)
    op.create_index(op.f('ix_playback_session_device_id'), 'playback_session', ['device_id'], unique=False)
    op.create_index(op.f('ix_playback_session_episode_id'), 'playback_session', ['episode_id'], unique=False)
    op.create_index('ix_playback_session_status', 'playback_session', ['status'], unique=False)
    op.create_index('ix_playback_session_user_content', 'playback_session', ['user_id', 'content_id'], unique=False)
    op.create_index(op.f('ix_playback_session_user_id'), 'playback_session', ['user_id'], unique=False)
    op.create_table('streaming_quality_profile',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('resolution', sa.String(length=20), nullable=False),
    sa.Column('bitrate_kbps', sa.Integer(), nullable=False),
    sa.Column('fps', sa.Integer(), nullable=True),
    sa.Column('video_codec', sa.String(length=50), nullable=True),
    sa.Column('audio_codec', sa.String(length=50), nullable=True),
    sa.Column('audio_bitrate_kbps', sa.Integer(), nullable=True),
    sa.Column('supported_devices', postgresql.ARRAY(sa.String()), nullable=False),
    sa.Column('min_bandwidth_kbps', sa.Integer(), nullable=False),
    sa.Column('max_bandwidth_kbps', sa.Integer(), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('name')
    )
    op.create_index('ix_quality_profile_resolution_bitrate', 'streaming_quality_profile', ['resolution', 'bitrate_kbps'], unique=False)
    op.create_table('streaming_statistics',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('period_start', sa.DateTime(), nullable=False),
    sa.Column('period_end', sa.DateTime(), nullable=False),
    sa.Column('period_type', sa.String(length=20), nullable=False),
    sa.Column('total_streams', sa.Integer(), nullable=True),
    sa.Column('unique_viewers', sa.Integer(), nullable=True),
    sa.Column('total_watch_time_hours', sa.Float(), nullable=True),
    sa.Column('average_watch_time_minutes', sa.Float(), nullable=True),
    sa.Column('completion_rate', sa.Float(), nullable=True),
    sa.Column('average_resolution', sa.String(length=20), nullable=True),
    sa.Column('average_bitrate_kbps', sa.Integer(), nullable=True),
    sa.Column('average_buffer_ratio', sa.Float(), nullable=True),
    sa.Column('total_errors', sa.Integer(), nullable=True),
    sa.Column('stalls_per_session', sa.Float(), nullable=True),
    sa.Column('top_regions', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('content_id', 'period_start', 'period_type', name='_stats_period_uc')
    )
    op.create_index('ix_stats_period', 'streaming_statistics', ['period_start', 'period_type'], unique=False)
    op.create_index(op.f('ix_streaming_statistics_content_id'), 'streaming_statistics', ['content_id'], unique=False)
    op.create_index(op.f('ix_streaming_statistics_period_start'), 'streaming_statistics', ['period_start'], unique=False)
    op.create_table('transcoding_job',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('episode_id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('status', sa.Enum('PENDING', 'PROCESSING', 'COMPLETED', 'FAILED', name='transcodingstatus'), nullable=False),
    sa.Column('priority', sa.Integer(), nullable=True),
    sa.Column('input_file_path', sa.String(length=500), nullable=False),
    sa.Column('input_duration_seconds', sa.Integer(), nullable=True),
    sa.Column('input_file_size_mb', sa.Float(), nullable=True),
    sa.Column('target_resolutions', postgresql.ARRAY(sa.String()), nullable=False),
    sa.Column('target_bitrates', postgresql.ARRAY(sa.Integer()), nullable=False),
    sa.Column('output_paths', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('worker_id', sa.String(length=100), nullable=True),
    sa.Column('started_at', sa.DateTime(), nullable=True),
    sa.Column('completed_at', sa.DateTime(), nullable=True),
    sa.Column('progress_percent', sa.Integer(), nullable=True),
    sa.Column('error_message', sa.Text(), nullable=True),
    sa.Column('estimated_time_remaining_seconds', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_transcoding_job_content_id'), 'transcoding_job', ['content_id'], unique=False)
    op.create_index(op.f('ix_transcoding_job_episode_id'), 'transcoding_job', ['episode_id'], unique=False)
    op.create_index(op.f('ix_transcoding_job_status'), 'transcoding_job', ['status'], unique=False)
    op.create_index('ix_transcoding_job_status_priority', 'transcoding_job', ['status', 'priority'], unique=False)
    op.create_index('ix_transcoding_job_worker', 'transcoding_job', ['worker_id', 'status'], unique=False)
    op.create_table('video_manifest',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('episode_id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('protocol', sa.Enum('HLS', 'DASH', 'SMOOTH_STREAMING', name='deliveryprotocol'), nullable=False),
    sa.Column('manifest_url', sa.String(length=500), nullable=False),
    sa.Column('manifest_content', sa.Text(), nullable=False),
    sa.Column('variants', postgresql.ARRAY(sa.String()), nullable=False),
    sa.Column('available_bitrates', postgresql.ARRAY(sa.Integer()), nullable=False),
    sa.Column('include_subtitles', sa.Boolean(), nullable=True),
    sa.Column('include_closed_captions', sa.Boolean(), nullable=True),
    sa.Column('live_edge_seconds', sa.Integer(), nullable=True),
    sa.Column('target_segment_duration_seconds', sa.Integer(), nullable=True),
    sa.Column('generated_at', sa.DateTime(), nullable=False),
    sa.Column('expires_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('episode_id', 'protocol', name='_manifest_episode_protocol_uc')
    )
    op.create_index('ix_manifest_content_protocol', 'video_manifest', ['content_id', 'protocol'], unique=False)
    op.create_index(op.f('ix_video_manifest_content_id'), 'video_manifest', ['content_id'], unique=False)
    op.create_index(op.f('ix_video_manifest_episode_id'), 'video_manifest', ['episode_id'], unique=False)
    op.create_index(op.f('ix_video_manifest_protocol'), 'video_manifest', ['protocol'], unique=False)
    op.create_table('accessibility_configs',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('captions_enabled', sa.Boolean(), nullable=False),
    sa.Column('audio_description', sa.Boolean(), nullable=False),
    sa.Column('keyboard_nav', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_accessibility_configs_content_id'), 'accessibility_configs', ['content_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_accessibility_configs_content_id'), table_name='accessibility_configs')
    op.drop_table('accessibility_configs')
    op.drop_index(op.f('ix_video_manifest_protocol'), table_name='video_manifest')
    op.drop_index(op.f('ix_video_manifest_episode_id'), table_name='video_manifest')
    op.drop_index(op.f('ix_video_manifest_content_id'), table_name='video_manifest')
    op.drop_index('ix_manifest_content_protocol', table_name='video_manifest')
    op.drop_table('video_manifest')
    op.drop_index('ix_transcoding_job_worker', table_name='transcoding_job')
    op.drop_index('ix_transcoding_job_status_priority', table_name='transcoding_job')
    op.drop_index(op.f('ix_transcoding_job_status'), table_name='transcoding_job')
    op.drop_index(op.f('ix_transcoding_job_episode_id'), table_name='transcoding_job')
    op.drop_index(op.f('ix_transcoding_job_content_id'), table_name='transcoding_job')
    op.drop_table('transcoding_job')
    op.drop_index(op.f('ix_streaming_statistics_period_start'), table_name='streaming_statistics')
    op.drop_index(op.f('ix_streaming_statistics_content_id'), table_name='streaming_statistics')
    op.drop_index('ix_stats_period', table_name='streaming_statistics')
    op.drop_table('streaming_statistics')
    op.drop_index('ix_quality_profile_resolution_bitrate', table_name='streaming_quality_profile')
    op.drop_table('streaming_quality_profile')
    op.drop_index(op.f('ix_playback_session_user_id'), table_name='playback_session')
    op.drop_index('ix_playback_session_user_content', table_name='playback_session')
    op.drop_index('ix_playback_session_status', table_name='playback_session')
    op.drop_index(op.f('ix_playback_session_episode_id'), table_name='playback_session')
    op.drop_index(op.f('ix_playback_session_device_id'), table_name='playback_session')
    op.drop_index('ix_playback_session_device', table_name='playback_session')
    op.drop_index(op.f('ix_playback_session_content_id'), table_name='playback_session')
    op.drop_table('playback_session')
    op.drop_index(op.f('ix_drm_configs_content_id'), table_name='drm_configs')
    op.drop_table('drm_configs')
    op.drop_index(op.f('ix_download_session_user_id'), table_name='download_session')
    op.drop_index('ix_download_session_user_device', table_name='download_session')
    op.drop_index('ix_download_session_status', table_name='download_session')
    op.drop_index(op.f('ix_download_session_episode_id'), table_name='download_session')
    op.drop_index(op.f('ix_download_session_device_id'), table_name='download_session')
    op.drop_table('download_session')
    op.drop_index(op.f('ix_content_maturity_maturity_rating'), table_name='content_maturity')
    op.drop_index(op.f('ix_content_maturity_content_id'), table_name='content_maturity')
    op.drop_index('idx_maturity_rating', table_name='content_maturity')
    op.drop_table('content_maturity')
    op.drop_table('cdn_region')
    # drop_table leaves PostgreSQL enum types behind; drop them so that
    # `downgrade base` followed by `upgrade head` works on the same database.
    op.execute("DROP TYPE IF EXISTS deliveryprotocol")
    op.execute("DROP TYPE IF EXISTS playbacksessionstatus")
    op.execute("DROP TYPE IF EXISTS transcodingstatus")
