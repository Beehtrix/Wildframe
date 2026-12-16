"""baseline: schema as created by the models before migrations were adopted

On an empty database `alembic upgrade head` builds exactly what
`Base.metadata.create_all` built. Databases created by create_all /
scripts/init_schemas.py already have this schema: `alembic stamp 0001`
(see docs/OPERATIONS.md).

Revision ID: 0001
Revises: 
Create Date: 2026-12-11 04:32:12.403166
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
    op.create_table('outbox_events',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('topic', sa.Text(), nullable=False),
    sa.Column('event_key', sa.Text(), nullable=True),
    sa.Column('payload', sa.JSON(), nullable=False),
    sa.Column('status', sa.Enum('PENDING', 'DISPATCHED', name='outboxeventstatus'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('dispatched_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_outbox_status_created', 'outbox_events', ['status', 'created_at'], unique=False)
    op.create_index(op.f('ix_outbox_events_status'), 'outbox_events', ['status'], unique=False)
    op.create_table('pipeline_jobs',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('upload_session_id', sa.UUID(), nullable=False),
    sa.Column('idempotency_key', sa.String(length=128), nullable=True),
    sa.Column('current_stage', sa.String(length=100), nullable=True),
    sa.Column('status', sa.Enum('PENDING', 'RUNNING', 'FAILED', 'COMPLETED', name='pipelinejobstatus'), nullable=False),
    sa.Column('stage_versions', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('retries', sa.Integer(), nullable=False),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('context', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('leased_by', sa.String(length=128), nullable=True),
    sa.Column('leased_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_pipeline_job_idempotency_key', 'pipeline_jobs', ['idempotency_key'], unique=False)
    op.create_index('idx_pipeline_job_status', 'pipeline_jobs', ['status'], unique=False)
    op.create_index('idx_pipeline_job_upload_session', 'pipeline_jobs', ['upload_session_id'], unique=False)
    op.create_index(op.f('ix_pipeline_jobs_content_id'), 'pipeline_jobs', ['content_id'], unique=False)
    op.create_index(op.f('ix_pipeline_jobs_idempotency_key'), 'pipeline_jobs', ['idempotency_key'], unique=True)
    op.create_index(op.f('ix_pipeline_jobs_status'), 'pipeline_jobs', ['status'], unique=False)
    op.create_index(op.f('ix_pipeline_jobs_upload_session_id'), 'pipeline_jobs', ['upload_session_id'], unique=False)
    op.create_table('streaming_quality_profile',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('bitrates', sa.ARRAY(sa.Integer()), nullable=False),
    sa.Column('resolutions', sa.ARRAY(sa.String()), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('transcoding_jobs',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('source_url', sa.String(length=2048), nullable=False),
    sa.Column('status', sa.Enum('PENDING', 'PROCESSING', 'COMPLETED', 'FAILED', name='transcodingstatus'), nullable=True),
    sa.Column('progress_percentage', sa.Integer(), nullable=True),
    sa.Column('output_hls_url', sa.String(length=2048), nullable=True),
    sa.Column('output_dash_url', sa.String(length=2048), nullable=True),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_transcoding_status', 'transcoding_jobs', ['status'], unique=False)
    op.create_index(op.f('ix_transcoding_jobs_content_id'), 'transcoding_jobs', ['content_id'], unique=True)
    op.create_table('video_manifest',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('episode_id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('protocol', sa.Enum('HLS', 'DASH', name='deliveryprotocol'), nullable=False),
    sa.Column('manifest_url', sa.String(length=500), nullable=False),
    sa.Column('manifest_content', sa.Text(), nullable=False),
    sa.Column('variants', sa.ARRAY(sa.String()), nullable=False),
    sa.Column('available_bitrates', sa.ARRAY(sa.Integer()), nullable=False),
    sa.Column('include_subtitles', sa.Boolean(), nullable=True),
    sa.Column('include_closed_captions', sa.Boolean(), nullable=True),
    sa.Column('live_edge_seconds', sa.Integer(), nullable=True),
    sa.Column('target_segment_duration_seconds', sa.Integer(), nullable=True),
    sa.Column('generated_at', sa.DateTime(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_video_manifest_content_id'), 'video_manifest', ['content_id'], unique=False)
    op.create_index(op.f('ix_video_manifest_episode_id'), 'video_manifest', ['episode_id'], unique=False)
    op.create_table('pipeline_stage_logs',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('job_id', sa.UUID(), nullable=False),
    sa.Column('stage', sa.String(length=50), nullable=False),
    sa.Column('status', sa.Enum('SUCCESS', 'FAILED', 'SKIPPED', name='pipelinestagestatus'), nullable=False),
    sa.Column('duration_ms', sa.Integer(), nullable=False),
    sa.Column('message', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['job_id'], ['pipeline_jobs.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_stage_log_job', 'pipeline_stage_logs', ['job_id', 'created_at'], unique=False)
    op.create_index('idx_stage_log_stage', 'pipeline_stage_logs', ['stage'], unique=False)
    op.create_index(op.f('ix_pipeline_stage_logs_job_id'), 'pipeline_stage_logs', ['job_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_pipeline_stage_logs_job_id'), table_name='pipeline_stage_logs')
    op.drop_index('idx_stage_log_stage', table_name='pipeline_stage_logs')
    op.drop_index('idx_stage_log_job', table_name='pipeline_stage_logs')
    op.drop_table('pipeline_stage_logs')
    op.drop_index(op.f('ix_video_manifest_episode_id'), table_name='video_manifest')
    op.drop_index(op.f('ix_video_manifest_content_id'), table_name='video_manifest')
    op.drop_table('video_manifest')
    op.drop_index(op.f('ix_transcoding_jobs_content_id'), table_name='transcoding_jobs')
    op.drop_index('idx_transcoding_status', table_name='transcoding_jobs')
    op.drop_table('transcoding_jobs')
    op.drop_table('streaming_quality_profile')
    op.drop_index(op.f('ix_pipeline_jobs_upload_session_id'), table_name='pipeline_jobs')
    op.drop_index(op.f('ix_pipeline_jobs_status'), table_name='pipeline_jobs')
    op.drop_index(op.f('ix_pipeline_jobs_idempotency_key'), table_name='pipeline_jobs')
    op.drop_index(op.f('ix_pipeline_jobs_content_id'), table_name='pipeline_jobs')
    op.drop_index('idx_pipeline_job_upload_session', table_name='pipeline_jobs')
    op.drop_index('idx_pipeline_job_status', table_name='pipeline_jobs')
    op.drop_index('idx_pipeline_job_idempotency_key', table_name='pipeline_jobs')
    op.drop_table('pipeline_jobs')
    op.drop_index(op.f('ix_outbox_events_status'), table_name='outbox_events')
    op.drop_index('idx_outbox_status_created', table_name='outbox_events')
    op.drop_table('outbox_events')
    # drop_table leaves PostgreSQL enum types behind; drop them so that
    # `downgrade base` followed by `upgrade head` works on the same database.
    op.execute("DROP TYPE IF EXISTS deliveryprotocol")
    op.execute("DROP TYPE IF EXISTS outboxeventstatus")
    op.execute("DROP TYPE IF EXISTS pipelinejobstatus")
    op.execute("DROP TYPE IF EXISTS pipelinestagestatus")
    op.execute("DROP TYPE IF EXISTS transcodingstatus")
