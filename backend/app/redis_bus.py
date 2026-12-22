"""Redis Pub/Sub bus with in-process fallback, rate limiting, and leader lock."""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, Deque, Dict, Optional, Set

import redis.asyncio as aioredis

from app.config import get_settings

logger = logging.getLogger(__name__)


def match_channel(match_id: str) -> str:
    return f"krikbuzz:match:{match_id}"


class RedisBus:
    """Handles cross-instance WebSocket fan-out via Redis Pub/Sub.

    Falls back gracefully to an in-process asyncio queue bus when Redis is
    unreachable (for example during standalone unit/contract tests).
    """

    def __init__(self) -> None:
        self._redis: Optional[aioredis.Redis] = None
        self._pubsub_redis: Optional[aioredis.Redis] = None
        self._local_subscribers: Dict[str, Set[asyncio.Queue[dict]]] = defaultdict(set)
        self._local_rate_limits: Dict[str, Deque[float]] = defaultdict(deque)
        self._instance_id: str = str(uuid.uuid4())
        self._redis_available: bool = False
        self._lock = asyncio.Lock()

    @property
    def instance_id(self) -> str:
        return self._instance_id

    @property
    def redis_available(self) -> bool:
        return self._redis_available

    async def connect(self) -> None:
        settings = get_settings()
        try:
            client = aioredis.from_url(
                settings.redis_url,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=2.0,
                socket_timeout=2.0,
                socket_keepalive=True,
            )
            pubsub_client = aioredis.from_url(
                settings.redis_url,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=2.0,
                socket_timeout=None,  # Pub/Sub listen() blocks indefinitely between messages
                socket_keepalive=True,
                health_check_interval=30,
            )
            await client.ping()
            await pubsub_client.ping()
            self._redis = client
            self._pubsub_redis = pubsub_client
            self._redis_available = True
            logger.info("Connected to Redis bus (instance=%s)", self._instance_id)
        except Exception as exc:
            logger.warning("Redis unavailable (%s); using in-process pub/sub fallback.", exc)
            self._redis = None
            self._pubsub_redis = None
            self._redis_available = False

    async def close(self) -> None:
        for client in (self._redis, self._pubsub_redis):
            if client is not None:
                try:
                    await client.aclose()
                except Exception:
                    pass
        self._redis = None
        self._pubsub_redis = None
        self._redis_available = False

    async def publish(self, match_id: str, payload: Dict[str, Any]) -> None:
        channel = match_channel(match_id)
        serialized = json.dumps(payload, default=str)

        if self._redis is not None and self._redis_available:
            try:
                await self._redis.publish(channel, serialized)
                return
            except Exception as exc:
                logger.warning("Redis publish failed (%s); falling back to local bus.", exc)
                self._redis_available = False

        for queue in list(self._local_subscribers.get(channel, set())):
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                pass

    @asynccontextmanager
    async def subscribe(self, match_id: str) -> AsyncIterator[asyncio.Queue[dict]]:
        """Subscribe BEFORE querying DB for replay so no live ball is missed."""
        channel = match_channel(match_id)
        queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=2048)

        pubsub = None
        reader_task: Optional[asyncio.Task] = None

        if self._pubsub_redis is not None and self._redis_available:
            try:
                pubsub = self._pubsub_redis.pubsub()
                await pubsub.subscribe(channel)

                async def _reader() -> None:
                    while True:
                        try:
                            message = await pubsub.get_message(
                                ignore_subscribe_messages=True,
                                timeout=10.0,
                            )
                            if message is None:
                                continue
                            raw = message.get("data")
                            if not raw:
                                continue
                            try:
                                parsed = json.loads(raw)
                            except json.JSONDecodeError:
                                continue
                            try:
                                queue.put_nowait(parsed)
                            except asyncio.QueueFull:
                                pass
                        except asyncio.CancelledError:
                            raise
                        except (asyncio.TimeoutError, TimeoutError):
                            continue
                        except Exception as exc:
                            logger.warning("Redis subscriber loop ended (%s)", exc)
                            break

                reader_task = asyncio.create_task(_reader())
            except Exception as exc:
                logger.warning("Redis subscribe failed (%s); using local subscriber.", exc)
                pubsub = None
                reader_task = None

        if pubsub is None:
            self._local_subscribers[channel].add(queue)

        try:
            yield queue
        finally:
            if reader_task is not None:
                reader_task.cancel()
                try:
                    await reader_task
                except (asyncio.CancelledError, Exception):
                    pass
            if pubsub is not None:
                try:
                    await pubsub.unsubscribe(channel)
                    await pubsub.aclose()
                except Exception:
                    pass
            else:
                self._local_subscribers[channel].discard(queue)

    async def check_rate_limit(
        self,
        key: str,
        limit: int,
        window_seconds: int,
    ) -> bool:
        """Sliding-window rate limit check. Returns True if allowed, False if limited."""
        now = time.time()
        window_start = now - window_seconds

        if self._redis is not None and self._redis_available:
            try:
                member = f"{now}:{uuid.uuid4().hex[:8]}"
                pipe = self._redis.pipeline()
                pipe.zremrangebyscore(key, 0, window_start)
                pipe.zcard(key)
                results = await pipe.execute()
                current_count = int(results[1])
                if current_count >= limit:
                    return False
                pipe = self._redis.pipeline()
                pipe.zadd(key, {member: now})
                pipe.expire(key, window_seconds + 2)
                await pipe.execute()
                return True
            except Exception as exc:
                logger.warning("Redis rate limit failed (%s); falling back to memory.", exc)

        async with self._lock:
            bucket = self._local_rate_limits[key]
            while bucket and bucket[0] <= window_start:
                bucket.popleft()
            if len(bucket) >= limit:
                return False
            bucket.append(now)
            return True

    async def acquire_leader_lock(self, lock_key: str, ttl_seconds: int = 15) -> bool:
        """Distributed leader lock so only one API instance drives the simulator."""
        if self._redis is not None and self._redis_available:
            try:
                current = await self._redis.get(lock_key)
                if current == self._instance_id:
                    await self._redis.expire(lock_key, ttl_seconds)
                    return True
                acquired = await self._redis.set(
                    lock_key,
                    self._instance_id,
                    nx=True,
                    ex=ttl_seconds,
                )
                return bool(acquired)
            except Exception as exc:
                logger.warning("Redis leader lock check failed (%s)", exc)
                return True
        return True

    async def release_leader_lock(self, lock_key: str) -> None:
        if self._redis is not None and self._redis_available:
            try:
                script = """
                if redis.call("get", KEYS[1]) == ARGV[1] then
                    return redis.call("del", KEYS[1])
                else
                    return 0
                end
                """
                await self._redis.eval(script, 1, lock_key, self._instance_id)
            except Exception:
                pass


bus = RedisBus()
