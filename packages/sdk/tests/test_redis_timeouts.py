from unittest.mock import patch

from wildframe_events.subscriber import RedisDeduplicationStore


def test_redis_dedup_sets_socket_timeouts():
    with patch("redis.asyncio.Redis.from_url") as from_url:
        RedisDeduplicationStore(redis_url="redis://x:6379/0")
    kwargs = from_url.call_args.kwargs
    assert kwargs["socket_timeout"] == 2.0
    assert kwargs["socket_connect_timeout"] == 2.0
