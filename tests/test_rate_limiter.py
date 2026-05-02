"""Tests for api.services.rate_limiter"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime

from api.routers.billing import Tier
from api.services.rate_limiter import (
    TIER_LIMITS,
    _usage_key,
    check_and_increment,
    get_current_usage,
    require_within_limit,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_redis(current_value: int) -> AsyncMock:
    """Return a mocked async Redis client whose incr returns current_value."""
    r = AsyncMock()
    r.incr = AsyncMock(return_value=current_value)
    r.expire = AsyncMock(return_value=True)
    r.get = AsyncMock(return_value=str(current_value))
    return r


# ---------------------------------------------------------------------------
# _usage_key
# ---------------------------------------------------------------------------

def test_usage_key_format():
    key = _usage_key("user123", "2026-05")
    assert key == "ctud:usage:user123:2026-05"


def test_usage_key_includes_user_and_month():
    key = _usage_key("abc", "2025-12")
    assert "abc" in key
    assert "2025-12" in key


# ---------------------------------------------------------------------------
# TIER_LIMITS
# ---------------------------------------------------------------------------

def test_free_tier_limit_is_1000():
    assert TIER_LIMITS[Tier.FREE] == 1_000


def test_dev_tier_limit():
    assert TIER_LIMITS[Tier.DEV] == 50_000


def test_pro_tier_limit():
    assert TIER_LIMITS[Tier.PRO] == 500_000


def test_team_tier_limit():
    assert TIER_LIMITS[Tier.TEAM] == 5_000_000


def test_enterprise_tier_is_unlimited():
    assert TIER_LIMITS[Tier.ENTERPRISE] is None


# ---------------------------------------------------------------------------
# check_and_increment — counter increments
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_check_and_increment_calls_redis_incr():
    r = _make_redis(1)
    result = await check_and_increment("u1", Tier.FREE, redis=r)
    r.incr.assert_awaited_once()
    assert result is True


@pytest.mark.asyncio
async def test_check_and_increment_sets_expiry_on_first_write():
    r = _make_redis(1)  # incr returns 1 → first write
    await check_and_increment("u1", Tier.FREE, redis=r)
    r.expire.assert_awaited_once()


@pytest.mark.asyncio
async def test_check_and_increment_no_expire_after_first_write():
    r = _make_redis(5)  # incr returns 5 → not first write
    await check_and_increment("u1", Tier.FREE, redis=r)
    r.expire.assert_not_awaited()


@pytest.mark.asyncio
async def test_check_and_increment_returns_true_within_limit():
    r = _make_redis(500)  # well under 1,000
    result = await check_and_increment("u1", Tier.FREE, redis=r)
    assert result is True


@pytest.mark.asyncio
async def test_check_and_increment_returns_true_at_exact_limit():
    r = _make_redis(1_000)  # exactly at limit
    result = await check_and_increment("u1", Tier.FREE, redis=r)
    assert result is True


@pytest.mark.asyncio
async def test_check_and_increment_returns_false_over_limit():
    r = _make_redis(1_001)  # one over limit
    result = await check_and_increment("u1", Tier.FREE, redis=r)
    assert result is False


@pytest.mark.asyncio
async def test_check_and_increment_returns_false_when_over_limit():
    """Explicit test: free tier limit is 1,000 — 1,001 should fail."""
    mock_redis = _make_redis(1_001)
    allowed = await check_and_increment("user42", Tier.FREE, redis=mock_redis)
    assert allowed is False


@pytest.mark.asyncio
async def test_check_and_increment_enterprise_always_true():
    """Enterprise tier has no limit — always allowed regardless of count."""
    r = _make_redis(10_000_000)
    result = await check_and_increment("u_enterprise", Tier.ENTERPRISE, redis=r)
    assert result is True
    # Redis incr should NOT be called for unlimited tier
    r.incr.assert_not_awaited()


@pytest.mark.asyncio
async def test_check_and_increment_dev_tier():
    r = _make_redis(50_001)  # one over dev limit
    result = await check_and_increment("u_dev", Tier.DEV, redis=r)
    assert result is False


@pytest.mark.asyncio
async def test_check_and_increment_pro_tier_within():
    r = _make_redis(499_999)
    result = await check_and_increment("u_pro", Tier.PRO, redis=r)
    assert result is True


# ---------------------------------------------------------------------------
# get_current_usage
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_get_current_usage_returns_int():
    r = AsyncMock()
    r.get = AsyncMock(return_value="42")
    count = await get_current_usage("u1", redis=r)
    assert count == 42


@pytest.mark.asyncio
async def test_get_current_usage_returns_zero_when_missing():
    r = AsyncMock()
    r.get = AsyncMock(return_value=None)
    count = await get_current_usage("u1", redis=r)
    assert count == 0


# ---------------------------------------------------------------------------
# require_within_limit dependency — 429 behaviour
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_require_within_limit_raises_429_when_over():
    from fastapi import HTTPException
    from starlette.testclient import TestClient
    from starlette.requests import Request as StarletteRequest

    # Build a minimal mock request
    mock_request = MagicMock()
    mock_request.state.user = {"user_id": "u_over", "tier": "free"}

    mock_redis = _make_redis(9999)  # way over limit

    with patch("api.services.rate_limiter.check_and_increment", new=AsyncMock(return_value=False)):
        with pytest.raises(HTTPException) as exc_info:
            await require_within_limit(mock_request)

    assert exc_info.value.status_code == 429


@pytest.mark.asyncio
async def test_require_within_limit_passes_when_within():
    mock_request = MagicMock()
    mock_request.state.user = {"user_id": "u_ok", "tier": "pro"}

    with patch("api.services.rate_limiter.check_and_increment", new=AsyncMock(return_value=True)):
        # Should not raise
        result = await require_within_limit(mock_request)
    assert result is None


@pytest.mark.asyncio
async def test_require_within_limit_defaults_to_free_tier_for_unknown():
    """If tier value is unrecognised, defaults to FREE."""
    from fastapi import HTTPException

    mock_request = MagicMock()
    mock_request.state.user = {"user_id": "u_weird", "tier": "gold"}

    with patch("api.services.rate_limiter.check_and_increment", new=AsyncMock(return_value=False)) as mock_cai:
        with pytest.raises(HTTPException):
            await require_within_limit(mock_request)

    # Called with FREE tier as fallback
    args, kwargs = mock_cai.call_args
    assert args[1] == Tier.FREE


@pytest.mark.asyncio
async def test_require_within_limit_raises_401_when_no_user():
    from fastapi import HTTPException

    mock_request = MagicMock()
    mock_request.state.user = None
    # Ensure getattr returns None
    del mock_request.state.user

    with pytest.raises(HTTPException) as exc_info:
        await require_within_limit(mock_request)

    assert exc_info.value.status_code == 401
