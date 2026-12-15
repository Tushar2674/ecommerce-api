import json
import time

import redis

from app.core.config import settings

# Short timeouts: a dead Redis must fail in half a second, not hang the request.
_client = (
    redis.Redis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_connect_timeout=0.5,
        socket_timeout=0.5,
    )
    if settings.redis_url
    else None
)
VERSION_KEY = "products:version"
RETRY_AFTER_SECONDS = 30

# Circuit breaker: after a failure, skip Redis until this time.
_down_until = 0.0


def _usable() -> bool:
    return _client is not None and time.monotonic() >= _down_until


def _mark_down() -> None:
    global _down_until
    _down_until = time.monotonic() + RETRY_AFTER_SECONDS


def products_version() -> str:
    if not _usable():
        return "0"
    try:
        return _client.get(VERSION_KEY) or "0"
    except redis.RedisError:
        _mark_down()
        return "0"


def bump_products_version() -> None:
    if not _usable():
        return
    try:
        _client.incr(VERSION_KEY)
    except redis.RedisError:
        _mark_down()


def cache_get(key: str):
    if not _usable():
        return None
    try:
        raw = _client.get(key)
    except redis.RedisError:
        _mark_down()
        return None
    return json.loads(raw) if raw else None


def cache_set(key: str, value, ttl: int = 60) -> None:
    if not _usable():
        return
    try:
        _client.setex(key, ttl, json.dumps(value))
    except redis.RedisError:
        _mark_down()
