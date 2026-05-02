"""Redis-based sliding window rate limiter keyed by user_id + month."""

import os
from datetime import datetime
from typing import Optional

import redis.asyncio as aioredis
from fastapi import Depends, HTTPException, Request, status

from api.routers.billing import Tier

# Tier monthly event limits (None = unlimited)
TIER_LIMITS: dict[Tier, Optional[int]] = {
    Tier.FREE:       1_000,
    Tier.DEV:        50_000,
    Tier.PRO:        500_000,
    Tier.TEAM:       5_000_000,
    Tier.ENTERPRISE: None,
}

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")

_redis_client: Optional[aioredis.Redis] = None


def get_redis() -> aioredis.Redis:
    """Return (or create) the shared async Redis client."""
    global _redis_client
    if _redis_client is None:
        _redis_client = aioredis.from_url(REDIS_URL, decode_responses=True)
    return _redis_client


def _usage_key(user_id: str, month: str) -> str:
    """Format: ctud:usage:{user_id}:{YYYY-MM}"""
    return f"ctud:usage:{user_id}:{month}"


async def check_and_increment(
    user_id: str,
    tier: Tier,
    *,
    redis: Optional[aioredis.Redis] = None,
) -> bool:
    """Increment the monthly event counter for user_id.

    Returns True if the user is within their tier limit (or the tier is
    unlimited), False if they have exceeded it.  The counter is incremented
    *before* checking so that every call counts — callers should treat a
    False return as a signal to reject the request.
    """
    limit = TIER_LIMITS[tier]
    if limit is None:
        # Enterprise — no limit; still track usage but always allow
        return True

    r = redis if redis is not None else get_redis()
    month = datetime.utcnow().strftime("%Y-%m")
    key = _usage_key(user_id, month)

    # Atomic increment and fetch new count
    new_count = await r.incr(key)

    # Set expiry on first write (2 months TTL is more than enough)
    if new_count == 1:
        await r.expire(key, 60 * 60 * 24 * 62)  # 62 days

    return new_count <= limit


async def get_current_usage(
    user_id: str,
    *,
    redis: Optional[aioredis.Redis] = None,
) -> int:
    """Return the current month's event count for user_id (0 if none)."""
    r = redis if redis is not None else get_redis()
    month = datetime.utcnow().strftime("%Y-%m")
    key = _usage_key(user_id, month)
    value = await r.get(key)
    return int(value) if value is not None else 0


# ---------------------------------------------------------------------------
# FastAPI dependency
# ---------------------------------------------------------------------------

async def require_within_limit(request: Request) -> None:
    """FastAPI dependency — raises HTTP 429 if the authenticated user is over
    their monthly event limit.

    Expects ``request.state.user`` to contain ``{"user_id": ..., "tier": ...}``.
    If ``tier`` is absent it defaults to FREE.
    """
    user = getattr(request.state, "user", None)
    if user is None:
        # Auth middleware should have already rejected the request; be safe.
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="not authenticated")

    user_id: str = user["user_id"]
    tier_raw: str = user.get("tier", Tier.FREE.value)
    try:
        tier = Tier(tier_raw)
    except ValueError:
        tier = Tier.FREE

    allowed = await check_and_increment(user_id, tier)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Monthly event limit reached for tier '{tier.value}'.",
        )
