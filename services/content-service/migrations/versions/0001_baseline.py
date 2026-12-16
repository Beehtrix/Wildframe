"""baseline: schema as created by the models before migrations were adopted

On an empty database `alembic upgrade head` builds exactly what
`Base.metadata.create_all` built. Databases created by create_all /
scripts/init_schemas.py already have this schema: `alembic stamp 0001`
(see docs/OPERATIONS.md).

Revision ID: 0001
Revises: 
Create Date: 2026-12-11 04:32:08.367037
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
    op.create_table('cast_member',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('slug', sa.String(length=255), nullable=False),
    sa.Column('bio', sa.Text(), nullable=True),
    sa.Column('birth_date', sa.DateTime(), nullable=True),
    sa.Column('image_url', sa.String(length=500), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_cast_member_name'), 'cast_member', ['name'], unique=False)
    op.create_index(op.f('ix_cast_member_slug'), 'cast_member', ['slug'], unique=True)
    op.create_table('content_series',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('title', sa.String(length=255), nullable=False),
    sa.Column('slug', sa.String(length=255), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('animation_style', sa.Enum('TRADITIONAL_2D', 'CGI_3D', 'STOP_MOTION', 'MOTION_GRAPHICS', 'HYBRID', 'PIXEL_ART', name='animationstyle'), nullable=True),
    sa.Column('total_seasons', sa.Integer(), nullable=False),
    sa.Column('total_episodes', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('creator_id', sa.UUID(), nullable=True),
    sa.Column('poster_url', sa.String(length=500), nullable=True),
    sa.Column('backdrop_url', sa.String(length=500), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_content_series_animation_style'), 'content_series', ['animation_style'], unique=False)
    op.create_index(op.f('ix_content_series_creator_id'), 'content_series', ['creator_id'], unique=False)
    op.create_index(op.f('ix_content_series_slug'), 'content_series', ['slug'], unique=True)
    op.create_index('ix_content_series_status', 'content_series', ['status'], unique=False)
    op.create_index(op.f('ix_content_series_title'), 'content_series', ['title'], unique=False)
    op.create_table('genre',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('slug', sa.String(length=100), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('icon_url', sa.String(length=500), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_genre_name'), 'genre', ['name'], unique=True)
    op.create_index(op.f('ix_genre_slug'), 'genre', ['slug'], unique=True)
    op.create_table('content',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('title', sa.String(length=255), nullable=False),
    sa.Column('slug', sa.String(length=255), nullable=False),
    sa.Column('description', sa.Text(), nullable=False),
    sa.Column('content_type', sa.Enum('MOVIE', 'SERIES', 'DOCUMENTARY', 'SHORT_FILM', 'FEATURE_FILM', 'EPISODE', 'ANIMATIC', 'STORYBOARD', name='contenttype'), nullable=False),
    sa.Column('status', sa.Enum('DRAFT', 'PUBLISHED', 'ARCHIVED', name='contentstatus'), nullable=False),
    sa.Column('animation_style', sa.Enum('TRADITIONAL_2D', 'CGI_3D', 'STOP_MOTION', 'MOTION_GRAPHICS', 'HYBRID', 'PIXEL_ART', name='animationstyle'), nullable=True),
    sa.Column('maturity_rating', sa.String(length=20), nullable=True),
    sa.Column('dub_languages', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('subtitle_languages', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('creator_id', sa.UUID(), nullable=True),
    sa.Column('is_original', sa.Boolean(), nullable=False),
    sa.Column('premiere_date', sa.DateTime(), nullable=True),
    sa.Column('episode_number', sa.Integer(), nullable=True),
    sa.Column('season_number', sa.Integer(), nullable=True),
    sa.Column('series_id', sa.UUID(), nullable=True),
    sa.Column('release_date', sa.DateTime(), nullable=True),
    sa.Column('duration_minutes', sa.Integer(), nullable=True),
    sa.Column('original_language', sa.String(length=10), nullable=False),
    sa.Column('country', sa.String(length=100), nullable=True),
    sa.Column('poster_url', sa.String(length=500), nullable=True),
    sa.Column('backdrop_url', sa.String(length=500), nullable=True),
    sa.Column('trailer_url', sa.String(length=500), nullable=True),
    sa.Column('imdb_rating', sa.Float(), nullable=True),
    sa.Column('audience_score', sa.Float(), nullable=True),
    sa.Column('total_votes', sa.Integer(), nullable=True),
    sa.Column('content_rating', sa.String(length=20), nullable=True),
    sa.Column('is_premium', sa.Boolean(), nullable=True),
    sa.Column('price_usd', sa.Float(), nullable=True),
    sa.Column('can_download', sa.Boolean(), nullable=True),
    sa.Column('can_stream', sa.Boolean(), nullable=True),
    sa.Column('tags', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.Column('published_at', sa.DateTime(), nullable=True),
    sa.Column('deleted_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['series_id'], ['content_series.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_content_animation_style'), 'content', ['animation_style'], unique=False)
    op.create_index(op.f('ix_content_content_type'), 'content', ['content_type'], unique=False)
    op.create_index(op.f('ix_content_creator_id'), 'content', ['creator_id'], unique=False)
    op.create_index('ix_content_maturity_rating', 'content', ['maturity_rating'], unique=False)
    op.create_index(op.f('ix_content_release_date'), 'content', ['release_date'], unique=False)
    op.create_index(op.f('ix_content_series_id'), 'content', ['series_id'], unique=False)
    op.create_index(op.f('ix_content_slug'), 'content', ['slug'], unique=True)
    op.create_index(op.f('ix_content_title'), 'content', ['title'], unique=False)
    op.create_index('ix_content_type_status', 'content', ['content_type', 'status'], unique=False)
    op.create_table('content_cast',
    sa.Column('content_id', sa.UUID(), nullable=True),
    sa.Column('cast_id', sa.UUID(), nullable=True),
    sa.Column('role', sa.String(length=255), nullable=False),
    sa.ForeignKeyConstraint(['cast_id'], ['cast_member.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['content_id'], ['content.id'], ondelete='CASCADE'),
    sa.UniqueConstraint('content_id', 'cast_id', 'role', name='_content_cast_uc')
    )
    op.create_table('content_creator',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('creator_id', sa.UUID(), nullable=False),
    sa.Column('role', sa.String(length=50), nullable=False),
    sa.Column('credit_order', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['content_id'], ['content.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('content_id', 'creator_id', 'role', name='_content_creator_uc')
    )
    op.create_index(op.f('ix_content_creator_content_id'), 'content_creator', ['content_id'], unique=False)
    op.create_index(op.f('ix_content_creator_creator_id'), 'content_creator', ['creator_id'], unique=False)
    op.create_table('content_genre',
    sa.Column('content_id', sa.UUID(), nullable=True),
    sa.Column('genre_id', sa.UUID(), nullable=True),
    sa.ForeignKeyConstraint(['content_id'], ['content.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['genre_id'], ['genre.id'], ondelete='CASCADE'),
    sa.UniqueConstraint('content_id', 'genre_id', name='_content_genre_uc')
    )
    op.create_table('content_rating',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('rating', sa.Float(), nullable=False),
    sa.Column('review', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['content_id'], ['content.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('content_id', 'user_id', name='_content_rating_user_uc')
    )
    op.create_index(op.f('ix_content_rating_content_id'), 'content_rating', ['content_id'], unique=False)
    op.create_index('ix_content_rating_user', 'content_rating', ['content_id', 'user_id'], unique=False)
    op.create_index(op.f('ix_content_rating_user_id'), 'content_rating', ['user_id'], unique=False)
    op.create_table('content_recommendation',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('recommended_content_id', sa.UUID(), nullable=False),
    sa.Column('similarity_score', sa.Float(), nullable=False),
    sa.Column('recommendation_type', sa.String(length=50), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['content_id'], ['content.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['recommended_content_id'], ['content.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('content_id', 'recommended_content_id', name='_content_recommendation_uc')
    )
    op.create_index(op.f('ix_content_recommendation_content_id'), 'content_recommendation', ['content_id'], unique=False)
    op.create_index(op.f('ix_content_recommendation_recommended_content_id'), 'content_recommendation', ['recommended_content_id'], unique=False)
    op.create_index('ix_content_recommendation_score', 'content_recommendation', ['content_id', 'similarity_score'], unique=False)
    op.create_table('season',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('season_number', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(length=255), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('poster_url', sa.String(length=500), nullable=True),
    sa.Column('release_date', sa.DateTime(), nullable=True),
    sa.Column('episode_count', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['content_id'], ['content.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('content_id', 'season_number', name='_season_content_number_uc')
    )
    op.create_index(op.f('ix_season_content_id'), 'season', ['content_id'], unique=False)
    op.create_index('ix_season_content_number', 'season', ['content_id', 'season_number'], unique=False)
    op.create_table('episode',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('season_id', sa.UUID(), nullable=False),
    sa.Column('episode_number', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(length=255), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('duration_minutes', sa.Integer(), nullable=False),
    sa.Column('thumbnail_url', sa.String(length=500), nullable=True),
    sa.Column('release_date', sa.DateTime(), nullable=True),
    sa.Column('is_available', sa.Boolean(), nullable=True),
    sa.Column('audience_score', sa.Float(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['content_id'], ['content.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['season_id'], ['season.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('season_id', 'episode_number', name='_episode_season_number_uc')
    )
    op.create_index(op.f('ix_episode_content_id'), 'episode', ['content_id'], unique=False)
    op.create_index(op.f('ix_episode_season_id'), 'episode', ['season_id'], unique=False)
    op.create_index('ix_episode_season_number', 'episode', ['season_id', 'episode_number'], unique=False)
    op.create_table('ad_configs',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('consent_gated', sa.Boolean(), nullable=False),
    sa.Column('minor_safe', sa.Boolean(), nullable=False),
    sa.Column('tcf_required', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_ad_configs_content_id'), 'ad_configs', ['content_id'], unique=False)
    op.create_table('content_audits',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('event_type', sa.String(length=50), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=True),
    sa.Column('details', sa.Text(), nullable=True),
    sa.Column('encrypted', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_content_audits_content_id'), 'content_audits', ['content_id'], unique=False)
    op.create_index(op.f('ix_content_audits_event_type'), 'content_audits', ['event_type'], unique=False)
    op.create_table('content_dsar_records',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('dsar_id', sa.UUID(), nullable=False),
    sa.Column('content_type', sa.String(length=50), nullable=False),
    sa.Column('export_data', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_content_dsar_user', 'content_dsar_records', ['user_id'], unique=False)
    op.create_index(op.f('ix_content_dsar_records_dsar_id'), 'content_dsar_records', ['dsar_id'], unique=False)
    op.create_index(op.f('ix_content_dsar_records_user_id'), 'content_dsar_records', ['user_id'], unique=False)
    op.create_table('content_eu',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('avms_rating', sa.String(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_content_eu_content_id'), 'content_eu', ['content_id'], unique=False)
    op.create_table('content_india',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('grievance_tier', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_content_india_content_id'), 'content_india', ['content_id'], unique=False)
    op.create_table('reviews',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('rating', sa.Integer(), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('verified_viewer', sa.Boolean(), nullable=False),
    sa.Column('helpful_votes', sa.Integer(), nullable=False),
    sa.Column('moderated', sa.Boolean(), nullable=False),
    sa.Column('is_visible', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_review_content_rating', 'reviews', ['content_id', 'rating'], unique=False)
    op.create_index(op.f('ix_reviews_content_id'), 'reviews', ['content_id'], unique=False)
    op.create_index(op.f('ix_reviews_user_id'), 'reviews', ['user_id'], unique=False)
    op.create_table('rights_holders',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('type', sa.String(length=50), nullable=False),
    sa.Column('contact', sa.String(length=255), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('territorial_licenses',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('rights_holder_id', sa.UUID(), nullable=False),
    sa.Column('territory', sa.String(length=10), nullable=False),
    sa.Column('exclusive', sa.Boolean(), nullable=False),
    sa.Column('avail_start', sa.DateTime(timezone=True), nullable=False),
    sa.Column('avail_end', sa.DateTime(timezone=True), nullable=False),
    sa.Column('royalty_rate', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_license_content_territory', 'territorial_licenses', ['content_id', 'territory'], unique=False)
    op.create_index(op.f('ix_territorial_licenses_content_id'), 'territorial_licenses', ['content_id'], unique=False)
    op.create_index(op.f('ix_territorial_licenses_rights_holder_id'), 'territorial_licenses', ['rights_holder_id'], unique=False)
    op.create_index(op.f('ix_territorial_licenses_territory'), 'territorial_licenses', ['territory'], unique=False)
    op.create_table('content_transfers',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('residency', sa.String(length=10), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_content_transfers_content_id'), 'content_transfers', ['content_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_content_transfers_content_id'), table_name='content_transfers')
    op.drop_table('content_transfers')
    op.drop_index(op.f('ix_territorial_licenses_territory'), table_name='territorial_licenses')
    op.drop_index(op.f('ix_territorial_licenses_rights_holder_id'), table_name='territorial_licenses')
    op.drop_index(op.f('ix_territorial_licenses_content_id'), table_name='territorial_licenses')
    op.drop_index('idx_license_content_territory', table_name='territorial_licenses')
    op.drop_table('territorial_licenses')
    op.drop_table('rights_holders')
    op.drop_index(op.f('ix_reviews_user_id'), table_name='reviews')
    op.drop_index(op.f('ix_reviews_content_id'), table_name='reviews')
    op.drop_index('idx_review_content_rating', table_name='reviews')
    op.drop_table('reviews')
    op.drop_index(op.f('ix_content_india_content_id'), table_name='content_india')
    op.drop_table('content_india')
    op.drop_index(op.f('ix_content_eu_content_id'), table_name='content_eu')
    op.drop_table('content_eu')
    op.drop_index(op.f('ix_content_dsar_records_user_id'), table_name='content_dsar_records')
    op.drop_index(op.f('ix_content_dsar_records_dsar_id'), table_name='content_dsar_records')
    op.drop_index('idx_content_dsar_user', table_name='content_dsar_records')
    op.drop_table('content_dsar_records')
    op.drop_index(op.f('ix_content_audits_event_type'), table_name='content_audits')
    op.drop_index(op.f('ix_content_audits_content_id'), table_name='content_audits')
    op.drop_table('content_audits')
    op.drop_index(op.f('ix_ad_configs_content_id'), table_name='ad_configs')
    op.drop_table('ad_configs')
    op.drop_index('ix_episode_season_number', table_name='episode')
    op.drop_index(op.f('ix_episode_season_id'), table_name='episode')
    op.drop_index(op.f('ix_episode_content_id'), table_name='episode')
    op.drop_table('episode')
    op.drop_index('ix_season_content_number', table_name='season')
    op.drop_index(op.f('ix_season_content_id'), table_name='season')
    op.drop_table('season')
    op.drop_index('ix_content_recommendation_score', table_name='content_recommendation')
    op.drop_index(op.f('ix_content_recommendation_recommended_content_id'), table_name='content_recommendation')
    op.drop_index(op.f('ix_content_recommendation_content_id'), table_name='content_recommendation')
    op.drop_table('content_recommendation')
    op.drop_index(op.f('ix_content_rating_user_id'), table_name='content_rating')
    op.drop_index('ix_content_rating_user', table_name='content_rating')
    op.drop_index(op.f('ix_content_rating_content_id'), table_name='content_rating')
    op.drop_table('content_rating')
    op.drop_table('content_genre')
    op.drop_index(op.f('ix_content_creator_creator_id'), table_name='content_creator')
    op.drop_index(op.f('ix_content_creator_content_id'), table_name='content_creator')
    op.drop_table('content_creator')
    op.drop_table('content_cast')
    op.drop_index('ix_content_type_status', table_name='content')
    op.drop_index(op.f('ix_content_title'), table_name='content')
    op.drop_index(op.f('ix_content_slug'), table_name='content')
    op.drop_index(op.f('ix_content_series_id'), table_name='content')
    op.drop_index(op.f('ix_content_release_date'), table_name='content')
    op.drop_index('ix_content_maturity_rating', table_name='content')
    op.drop_index(op.f('ix_content_creator_id'), table_name='content')
    op.drop_index(op.f('ix_content_content_type'), table_name='content')
    op.drop_index(op.f('ix_content_animation_style'), table_name='content')
    op.drop_table('content')
    op.drop_index(op.f('ix_genre_slug'), table_name='genre')
    op.drop_index(op.f('ix_genre_name'), table_name='genre')
    op.drop_table('genre')
    op.drop_index(op.f('ix_content_series_title'), table_name='content_series')
    op.drop_index('ix_content_series_status', table_name='content_series')
    op.drop_index(op.f('ix_content_series_slug'), table_name='content_series')
    op.drop_index(op.f('ix_content_series_creator_id'), table_name='content_series')
    op.drop_index(op.f('ix_content_series_animation_style'), table_name='content_series')
    op.drop_table('content_series')
    op.drop_index(op.f('ix_cast_member_slug'), table_name='cast_member')
    op.drop_index(op.f('ix_cast_member_name'), table_name='cast_member')
    op.drop_table('cast_member')
    # drop_table leaves PostgreSQL enum types behind; drop them so that
    # `downgrade base` followed by `upgrade head` works on the same database.
    op.execute("DROP TYPE IF EXISTS animationstyle")
    op.execute("DROP TYPE IF EXISTS contentstatus")
    op.execute("DROP TYPE IF EXISTS contenttype")
