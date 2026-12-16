"""Regression for #1266: Genre.content must be a many-to-many collection.

Typed as a scalar, adding a second title to a genre made SQLAlchemy delete the
first title's content_genre row (silent data loss). Runs on real PostgreSQL via
the shared ``db_session`` fixture.
"""

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.models import Content, ContentStatus, ContentType, Genre, content_genre_association


def _title(slug: str) -> Content:
    return Content(
        title=slug,
        slug=slug,
        description="d",
        content_type=ContentType.MOVIE,
        status=ContentStatus.PUBLISHED,
    )


@pytest.mark.asyncio
async def test_three_titles_in_one_genre_keep_all_associations(db_session):
    genre = Genre(name="Drama", slug="drama")
    titles = [_title(f"t{i}") for i in range(3)]
    for title in titles:
        title.genres.append(genre)
    db_session.add_all([genre, *titles])
    await db_session.commit()

    rows = await db_session.scalar(select(func.count()).select_from(content_genre_association))
    assert rows == 3

    db_session.expire_all()
    loaded = (
        (await db_session.execute(select(Content).options(selectinload(Content.genres))))
        .scalars()
        .all()
    )
    assert len(loaded) == 3
    assert all([g.slug for g in c.genres] == ["drama"] for c in loaded)

    g = await db_session.scalar(
        select(Genre).where(Genre.slug == "drama").options(selectinload(Genre.content))
    )
    assert isinstance(g.content, list)
    assert {c.slug for c in g.content} == {"t0", "t1", "t2"}
