"""
Service layer for Content Service business logic.
Orchestrates repositories and business rules.
"""

import asyncio
import logging
import time
import uuid as _uuid
from datetime import timedelta
from uuid import UUID

from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import settings
from app.models import (
    AnimationStyle,
    ContentStatus,
    ContentType,
    content_cast_association,
)
from app.repositories import (
    OutboxRepository,
    CastMemberRepository,
    ContentRatingRepository,
    ContentRecommendationRepository,
    ContentRepository,
    EpisodeRepository,
    GenreRepository,
    SeasonRepository,
)
from app.schemas import (
    CastMemberCreateRequest,
    ContentCreateRequest,
    ContentPublishRequest,
    ContentRatingCreateRequest,
    ContentRecommendationCreateRequest,
    ContentUpdateRequest,
    EpisodeCreateRequest,
    EpisodeUpdateRequest,
    GenreCreateRequest,
    SeasonCreateRequest,
    SeasonUpdateRequest,
)

logger = logging.getLogger(__name__)

# ``content_cast.role`` is NOT NULL, so the association row cannot be written
# without one. ``CastMemberCreateRequest`` carries no role and the frontend only
# ever sends name/bio/slug (apps/web/src/types/index.ts), so the add path writes
# this default rather than inventing a new request field.
DEFAULT_CAST_ROLE = "cast"


class ContentService:
    """Service for content management."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.content_repo = ContentRepository(session)
        self.genre_repo = GenreRepository(session)
        self.cast_repo = CastMemberRepository(session)
        self.season_repo = SeasonRepository(session)
        self.episode_repo = EpisodeRepository(session)
        self.rating_repo = ContentRatingRepository(session)
        self.recommendation_repo = ContentRecommendationRepository(session)
        self.outbox_repo = OutboxRepository(session)

    # Transactional outbox (#1238)

    async def _enqueue(self, event) -> None:
        await self.outbox_repo.enqueue(str(event.topic), event.key, event.payload)

    async def drain_outbox(self) -> int:
        """Publish PENDING outbox rows to the bus and mark them dispatched.

        A failed publish leaves the row PENDING for the next drain
        (at-least-once; ``event_id`` is the row id so consumers can dedupe).
        The claim is committed before any publish, so no transaction is open
        while talking to the broker. Returns the number of rows dispatched.
        """
        from app.core.events import DomainEvent, get_event_publisher

        claim = f"{_uuid.uuid4()}"
        rows = await self.outbox_repo.claim_pending(
            claim,
            limit=settings.OUTBOX_BATCH_SIZE,
            claim_ttl=timedelta(seconds=settings.OUTBOX_CLAIM_TTL_SECONDS),
        )
        batch = [
            (
                row.id,
                DomainEvent(
                    topic=row.topic,
                    key=row.event_key or "",
                    payload=row.payload,
                    event_id=str(row.id),
                    producer="content-service",
                ),
            )
            for row in rows
        ]
        await self.outbox_repo.commit()
        # Publish only while the claim is safely ours (half the TTL).
        deadline = time.monotonic() + settings.OUTBOX_CLAIM_TTL_SECONDS / 2
        dispatched = 0
        publisher = get_event_publisher()
        for row_id, event in batch:
            remaining = deadline - time.monotonic()
            if remaining > 0:
                try:
                    await asyncio.wait_for(publisher.publish(event), remaining)
                except Exception:  # noqa: BLE001 - keep the row pending for retry
                    logger.exception(
                        "outbox publish failed for %s (%s); will retry", row_id, event.topic
                    )
                    remaining = 0
            if remaining <= 0:
                await self.outbox_repo.release_claim(row_id, claim)
            elif await self.outbox_repo.mark_dispatched(row_id, claim):
                dispatched += 1
            await self.outbox_repo.commit()
        return dispatched

    # Genre operations

    async def create_genre(self, request: GenreCreateRequest):
        """Create a new genre."""
        try:
            genre = await self.genre_repo.create(
                name=request.name,
                slug=request.slug,
                description=request.description,
                icon_url=request.icon_url,
            )
            await self.content_repo.commit()
            return genre
        except Exception as e:
            await self.content_repo.rollback()
            logger.error(f"Failed to create genre: {e}")
            raise

    async def get_genre(self, genre_id: UUID):
        """Get genre by ID."""
        return await self.genre_repo.get_by_id(genre_id)

    async def list_genres(self):
        """List all genres."""
        return await self.genre_repo.get_all()

    async def update_genre(self, genre_id: UUID, request: GenreCreateRequest):
        """Update a genre."""
        try:
            update_data = request.model_dump(exclude_unset=True)
            genre = await self.genre_repo.update(genre_id, **update_data)
            await self.content_repo.commit()
            return genre
        except Exception as e:
            await self.content_repo.rollback()
            logger.error(f"Failed to update genre: {e}")
            raise

    async def delete_genre(self, genre_id: UUID):
        """Delete genre."""
        try:
            success = await self.genre_repo.delete(genre_id)
            await self.content_repo.commit()
            return success
        except Exception as e:
            await self.content_repo.rollback()
            logger.error(f"Failed to delete genre: {e}")
            raise

    # Cast member operations

    async def create_cast_member(self, request: CastMemberCreateRequest):
        """Create a new cast member."""
        try:
            member = await self.cast_repo.create(
                name=request.name,
                slug=request.slug,
                bio=request.bio,
                birth_date=request.birth_date,
                image_url=request.image_url,
            )
            await self.content_repo.commit()
            return member
        except Exception as e:
            await self.content_repo.rollback()
            logger.error(f"Failed to create cast member: {e}")
            raise

    async def get_cast_member(self, member_id: UUID):
        """Get cast member by ID."""
        return await self.cast_repo.get_by_id(member_id)

    async def search_cast_members(self, name: str):
        """Search cast members by name."""
        return await self.cast_repo.search(name)

    # Content operations

    async def create_content(self, request: ContentCreateRequest):
        """Create new content."""
        try:
            genres: list = []
            if request.genre_ids:
                for genre_id in request.genre_ids:
                    genre = await self.genre_repo.get_by_id(genre_id)
                    if genre:
                        genres.append(genre)

            content = await self.content_repo.create(
                title=request.title,
                slug=request.slug,
                description=request.description,
                content_type=ContentType(request.content_type),
                release_date=request.release_date,
                duration_minutes=request.duration_minutes,
                original_language=request.original_language,
                country=request.country,
                poster_url=request.poster_url,
                backdrop_url=request.backdrop_url,
                trailer_url=request.trailer_url,
                imdb_rating=request.imdb_rating,
                content_rating=request.content_rating,
                is_premium=request.is_premium,
                can_download=request.can_download,
                can_stream=request.can_stream,
                price_usd=request.price_usd,
                genres=genres,
            )

            await self.content_repo.commit()
            content = await self.content_repo.get_by_id(content.id)  # type: ignore[assignment,arg-type]
            return content
        except Exception as e:
            await self.content_repo.rollback()
            logger.error(f"Failed to create content: {e}")
            raise

    async def get_content(self, content_id: UUID):
        """Get content by ID."""
        return await self.content_repo.get_by_id(content_id)

    async def list_content(
        self,
        page: int = 1,
        page_size: int = 20,
        content_type: str | None = None,
        status: str | None = None,
        genre_id: UUID | None = None,
    ):
        """List content with pagination and filters."""
        return await self.content_repo.list_filtered(
            page, page_size, content_type, status, genre_id
        )

    async def get_content_by_slug(self, slug: str):
        """Get content by slug."""
        return await self.content_repo.get_by_slug(slug)

    async def list_content_by_type(self, content_type: str):
        """List content by type."""
        return await self.content_repo.get_by_type(ContentType(content_type))

    async def list_content_by_genre(self, genre_id: UUID):
        """List content by genre."""
        return await self.content_repo.get_by_genre(genre_id)

    async def search_content(self, query: str):
        """Search content."""
        return await self.content_repo.search(query)

    async def get_trending_content(self, limit: int = 10):
        """Get trending content."""
        return await self.content_repo.get_trending(limit)

    async def get_premium_content(self):
        """Get premium content."""
        return await self.content_repo.get_premium()

    async def update_content(self, content_id: UUID, request: ContentUpdateRequest):
        """Update content."""
        try:
            update_data = request.model_dump(exclude_unset=True, exclude={"genre_ids"})
            content = await self.content_repo.update(content_id, **update_data)
            if content is None:
                await self.content_repo.rollback()
                return None

            # Update genres if provided
            if request.genre_ids is not None:
                content.genres.clear()
                for genre_id in request.genre_ids:
                    genre = await self.genre_repo.get_by_id(genre_id)
                    if genre:
                        content.genres.append(genre)

            await self.content_repo.commit()
            return content
        except Exception as e:
            await self.content_repo.rollback()
            logger.error(f"Failed to update content: {e}")
            raise

    async def publish_content(self, content_id: UUID, request: ContentPublishRequest):
        """Publish or archive content.

        Publishing to a non-published status emits ``content.unpublished``
        so downstream consumers (search-service) drop the document without
        waiting for a reindex (#227).
        """
        try:
            from datetime import datetime

            update_data = {"status": ContentStatus(request.status)}
            if request.status == "published":
                update_data["published_at"] = datetime.utcnow()  # type: ignore[assignment]

            content = await self.content_repo.update(content_id, **update_data)
            if content is not None:
                from app.core.events import content_published_event, content_unpublished_event

                # Same transaction as the status change: the event is durable
                # exactly when the new status is (transactional outbox, #1238).
                event = (
                    content_published_event(str(content_id))
                    if content.status == ContentStatus.PUBLISHED
                    else content_unpublished_event(str(content_id))
                )
                await self._enqueue(event)
            await self.content_repo.commit()
            return content
        except Exception as e:
            await self.content_repo.rollback()
            logger.error(f"Failed to publish content: {e}")
            raise

    async def delete_content(self, content_id: UUID):
        """Delete content.

        Emits ``content.deleted`` after commit so downstream consumers
        (search-service) remove the document (#227).
        """
        try:
            success = await self.content_repo.delete(content_id)
            if success:
                from app.core.events import content_deleted_event

                await self._enqueue(content_deleted_event(str(content_id)))
            await self.content_repo.commit()
            return success
        except Exception as e:
            await self.content_repo.rollback()
            logger.error(f"Failed to delete content: {e}")
            raise

    # Season operations

    async def create_season(self, content_id: UUID, request: SeasonCreateRequest):
        """Create a new season."""
        try:
            season = await self.season_repo.create(
                content_id=content_id,
                season_number=request.season_number,
                title=request.title,
                description=request.description,
                poster_url=request.poster_url,
                release_date=request.release_date,
            )
            await self.content_repo.commit()
            return await self.season_repo.get_by_id(season.id)  # type: ignore[arg-type]
        except Exception as e:
            await self.content_repo.rollback()
            logger.error(f"Failed to create season: {e}")
            raise

    async def get_season(self, content_id: UUID, season_id: UUID):
        """Get season by ID, scoped to its content."""
        season = await self.season_repo.get_by_id(season_id)
        if not season or season.content_id != content_id:
            return None
        return season

    async def list_content_seasons(self, content_id: UUID):
        """List all seasons for content."""
        return await self.season_repo.get_content_seasons(content_id)

    async def list_seasons(self, content_id: UUID):
        """List all seasons for content."""
        return await self.season_repo.get_content_seasons(content_id)

    async def delete_season(self, content_id: UUID, season_id: UUID):
        """Delete a season."""
        try:
            season = await self.season_repo.get_by_id(season_id)
            if not season or season.content_id != content_id:
                return False
            success = await self.season_repo.delete(season_id)
            await self.content_repo.commit()
            return success
        except Exception as e:
            await self.content_repo.rollback()
            logger.error(f"Failed to delete season: {e}")
            raise

    async def update_season(self, content_id: UUID, season_id: UUID, request: SeasonUpdateRequest):
        """Update season."""
        try:
            season = await self.season_repo.get_by_id(season_id)
            if not season or season.content_id != content_id:
                return None
            update_data = request.model_dump(exclude_unset=True)
            season = await self.season_repo.update(season_id, **update_data)
            await self.content_repo.commit()
            return season
        except Exception as e:
            await self.content_repo.rollback()
            logger.error(f"Failed to update season: {e}")
            raise

    # Episode operations

    async def create_episode(
        self, content_id: UUID, season_id: UUID, request: EpisodeCreateRequest
    ):
        """Create a new episode."""
        try:
            # The season must belong to the content in the path: both columns
            # are free, so without this check an episode can straddle two
            # unrelated catalog branches.
            season = await self.season_repo.get_by_id(season_id)
            if not season or season.content_id != content_id:
                return None

            episode = await self.episode_repo.create(
                content_id=content_id,
                season_id=season_id,
                episode_number=request.episode_number,
                title=request.title,
                duration_minutes=request.duration_minutes,
                description=request.description,
                thumbnail_url=request.thumbnail_url,
                release_date=request.release_date,
                is_available=request.is_available,
            )

            # Update season episode count
            episodes = await self.episode_repo.get_season_episodes(season_id)
            season.episode_count = len(episodes)  # type: ignore[assignment]

            await self.content_repo.commit()
            return episode
        except Exception as e:
            await self.content_repo.rollback()
            logger.error(f"Failed to create episode: {e}")
            raise

    async def get_episode(self, content_id: UUID, season_id: UUID, episode_id: UUID):
        """Get episode by ID, scoped to its season's content."""
        season = await self.season_repo.get_by_id(season_id)
        if not season or season.content_id != content_id:
            return None
        episode = await self.episode_repo.get_by_id(episode_id)
        if not episode or episode.season_id != season_id:
            return None
        return episode

    async def list_season_episodes(self, season_id: UUID):
        """List all episodes in season."""
        return await self.episode_repo.get_season_episodes(season_id)

    async def list_episodes(self, content_id: UUID, season_id: UUID):
        """List all episodes for a content's season."""
        season = await self.season_repo.get_by_id(season_id)
        if not season or season.content_id != content_id:
            return []
        return await self.episode_repo.get_season_episodes(season_id)

    async def delete_episode(self, content_id: UUID, season_id: UUID, episode_id: UUID):
        """Delete an episode."""
        try:
            season = await self.season_repo.get_by_id(season_id)
            if not season or season.content_id != content_id:
                return False
            episode = await self.episode_repo.get_by_id(episode_id)
            if not episode or episode.season_id != season_id:
                return False
            success = await self.episode_repo.delete(episode_id)
            if season:
                season.episode_count = len(await self.episode_repo.get_season_episodes(season_id))  # type: ignore[assignment]
            await self.content_repo.commit()
            return success
        except Exception as e:
            await self.content_repo.rollback()
            logger.error(f"Failed to delete episode: {e}")
            raise

    async def update_episode(
        self, content_id: UUID, season_id: UUID, episode_id: UUID, request: EpisodeUpdateRequest
    ):
        """Update episode."""
        try:
            season = await self.season_repo.get_by_id(season_id)
            if not season or season.content_id != content_id:
                return None
            episode = await self.episode_repo.get_by_id(episode_id)
            if not episode or episode.season_id != season_id:
                return None
            update_data = request.model_dump(exclude_unset=True)
            episode = await self.episode_repo.update(episode_id, **update_data)
            await self.content_repo.commit()
            return episode
        except Exception as e:
            await self.content_repo.rollback()
            logger.error(f"Failed to update episode: {e}")
            raise

    # Rating operations

    async def rate_content(
        self, content_id: UUID, user_id: UUID, request: ContentRatingCreateRequest
    ):
        """Rate content."""
        try:
            rating = await self.rating_repo.create(
                content_id=content_id, user_id=user_id, rating=request.rating, review=request.review
            )

            # Update content average score
            ratings = await self.rating_repo.get_content_ratings(content_id)
            if ratings:
                avg_score = sum(r.rating for r in ratings) / len(ratings)
                content = await self.content_repo.get_by_id(content_id)
                if content:
                    content.audience_score = avg_score  # type: ignore[assignment]
                    content.total_votes = len(ratings)  # type: ignore[assignment]

            await self.content_repo.commit()
            return rating
        except Exception as e:
            await self.content_repo.rollback()
            logger.error(f"Failed to rate content: {e}")
            raise

    async def get_content_ratings(self, content_id: UUID):
        """Get all ratings for content."""
        return await self.rating_repo.get_content_ratings(content_id)

    async def list_ratings(self, content_id: UUID):
        """List all ratings for content."""
        return await self.rating_repo.get_content_ratings(content_id)

    # Recommendation operations

    async def add_recommendation(
        self, content_id: UUID, request: ContentRecommendationCreateRequest
    ):
        """Add content recommendation."""
        try:
            recommendation = await self.recommendation_repo.create(
                content_id=content_id,
                recommended_content_id=request.recommended_content_id,
                similarity_score=request.similarity_score,
                recommendation_type=request.recommendation_type,
            )
            await self.content_repo.commit()
            return recommendation
        except Exception as e:
            await self.content_repo.rollback()
            logger.error(f"Failed to add recommendation: {e}")
            raise

    async def get_recommendations(self, content_id: UUID, limit: int = 10):
        """Get content recommendations."""
        return await self.recommendation_repo.get_recommendations(content_id, limit)

    async def remove_recommendation(self, recommendation_id: UUID):
        """Remove content recommendation."""
        try:
            success = await self.recommendation_repo.delete(recommendation_id)
            await self.content_repo.commit()
            return success
        except Exception as e:
            await self.content_repo.rollback()
            logger.error(f"Failed to remove recommendation: {e}")
            raise

    async def list_recommendations(self, content_id: UUID, limit: int = 10):
        """List content recommendations."""
        return await self.recommendation_repo.get_recommendations(content_id, limit)

    async def add_cast_member(self, content_id: UUID, request: CastMemberCreateRequest):
        """Add a cast member to content (creating the member if needed)."""
        try:
            content = await self.content_repo.get_by_id(content_id)
            if not content:
                return None

            member = await self.cast_repo.get_by_slug(request.slug) if request.slug else None
            if not member:
                member = await self.cast_repo.create(
                    name=request.name,
                    slug=request.slug,
                    bio=request.bio,
                    birth_date=request.birth_date,
                    image_url=request.image_url,
                )

            if member not in content.cast_members:
                # Write the association row explicitly rather than appending to
                # ``content.cast_members``: the ORM only populates the two FK
                # columns, leaving ``content_cast.role`` NULL, which is NOT
                # NULL — so the append raised NotNullViolationError against real
                # PostgreSQL on every single add (#858).
                await self.content_repo.session.execute(
                    insert(content_cast_association).values(
                        content_id=content.id,
                        cast_id=member.id,
                        role=DEFAULT_CAST_ROLE,
                    )
                )
                # ``expire_on_commit=False`` means the already-loaded collection
                # would keep its stale (pre-insert) contents, so drop it and let
                # the next read re-issue the selectinload.
                self.content_repo.session.expire(content, ["cast_members"])

            await self.content_repo.commit()
            return member
        except Exception as e:
            await self.content_repo.rollback()
            logger.error(f"Failed to add cast member: {e}")
            raise

    async def list_cast(self, content_id: UUID):
        """List cast members for content."""
        content = await self.content_repo.get_by_id(content_id)
        return content.cast_members if content else []

    # Animation-specific queries

    async def get_by_animation_style(
        self, animation_style: AnimationStyle, limit: int = 50, offset: int = 0
    ):
        """List content by animation style."""
        return await self.content_repo.get_by_animation_style(animation_style, limit, offset)

    async def get_series_episodes(self, series_id: UUID, limit: int = 50, offset: int = 0):
        """List episodes belonging to a series."""
        return await self.content_repo.get_series_episodes(series_id, limit, offset)

    async def get_creator_filmography(self, creator_id: UUID, limit: int = 50, offset: int = 0):
        """List content credited to a creator."""
        return await self.content_repo.get_creator_filmography(creator_id, limit, offset)
