"""Regression tests for faults that survived the Q2 mutation study (U6)."""

from uuid import uuid4

import pytest

from app.core.storage import storage_key_for
from app.services import UploadError
from tests.test_upload_state_machine import make_service

MIB = 1024 * 1024


@pytest.mark.asyncio
async def test_register_chunk_rejects_index_equal_to_total_chunks_even_if_storage_has_it():
    """``index == total_chunks`` is out of range by the range check itself.

    Storage metadata is a second, independent guard (object missing or wrong
    size), so a test with an empty store cannot tell whether the range check
    fired. Here the stub holds an object of exactly the size the chunk plan
    would expect for that index, so only the range check can refuse it.
    """
    service, repo = make_service()
    session, _uploads = await service.create_session(
        creator_id=uuid4(),
        filename="clip.mp4",
        mime="video/mp4",
        size_bytes=12 * MIB,
        chunk_size=5 * MIB,
    )
    assert session.total_chunks == 3

    # Bytes at the index-3 key, sized so the storage backstop would accept it.
    expected_size = session.size_bytes - session.chunk_size * (session.total_chunks - 1)
    service.storage.upload_bytes(
        storage_key_for(str(session.id), session.total_chunks), b"x" * expected_size, "video/mp4"
    )

    with pytest.raises(UploadError, match="out of range"):
        await service.register_chunk(session_id=session.id, index=session.total_chunks)

    assert await repo.count_chunks(session.id) == 0
