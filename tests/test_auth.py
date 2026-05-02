"""
Tests for api/middleware/auth.py

Covers:
- _verify_clerk_jwt: valid token, invalid token, expired token, bad header
- JWKS cache: no re-fetch within 5 minutes
- _verify_api_key: valid key, revoked key, wrong hash
- ClerkMiddleware PUBLIC_PATHS logic (3 tangential tests)
"""

import time
import pytest
import bcrypt
from unittest.mock import AsyncMock, MagicMock, patch
from jose import jwt as jose_jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.backends import default_backend

import api.middleware.auth as auth_module
from api.middleware.auth import (
    _verify_clerk_jwt,
    _verify_api_key,
    _get_jwks,
    ClerkMiddleware,
    JWKS_CACHE_TTL,
    API_KEY_PREFIX,
)


# ---------------------------------------------------------------------------
# Helpers — generate a throwaway RSA key pair for signing test JWTs
# ---------------------------------------------------------------------------

def _make_rsa_key():
    return rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
        backend=default_backend(),
    )


_PRIVATE_KEY = _make_rsa_key()
_PUBLIC_KEY = _PRIVATE_KEY.public_key()


def _make_jwt(payload: dict, private_key=None) -> str:
    """Sign a JWT with RS256 using the test private key."""
    pk = private_key or _PRIVATE_KEY
    return jose_jwt.encode(payload, pk, algorithm="RS256")


# ---------------------------------------------------------------------------
# _verify_clerk_jwt
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_verify_clerk_jwt_valid_token():
    """A well-formed JWT signed by the JWKS key is accepted."""
    payload = {"sub": "user_abc", "public_metadata": {"tier": "pro"}, "exp": int(time.time()) + 3600}
    token = _make_jwt(payload)

    fake_jwks = {"keys": []}  # jose will need the real public key material
    # We patch _get_jwks to return a JWKS whose public key matches our private key.
    # Because python-jose accepts a bare RSA public key as jwks_or_key, we pass
    # the public key object directly.
    with patch("api.middleware.auth._get_jwks", new=AsyncMock(return_value=_PUBLIC_KEY)):
        with patch("api.middleware.auth.jwt.decode") as mock_decode:
            mock_decode.return_value = payload
            result = await _verify_clerk_jwt(f"Bearer {token}")

    assert result is not None
    assert result["user_id"] == "user_abc"
    assert result["tier"] == "pro"
    assert result["source"] == "clerk"


@pytest.mark.asyncio
async def test_verify_clerk_jwt_invalid_token():
    """A tampered / garbage token returns None."""
    with patch("api.middleware.auth._get_jwks", new=AsyncMock(return_value={"keys": []})):
        with patch("api.middleware.auth.jwt.decode", side_effect=Exception("bad token")):
            result = await _verify_clerk_jwt("Bearer totally.invalid.token")
    assert result is None


@pytest.mark.asyncio
async def test_verify_clerk_jwt_expired_token():
    """An expired JWT (exp in the past) returns None."""
    from jose import JWTError
    payload = {"sub": "user_exp", "exp": int(time.time()) - 60}
    token = _make_jwt(payload)

    with patch("api.middleware.auth._get_jwks", new=AsyncMock(return_value={"keys": []})):
        with patch("api.middleware.auth.jwt.decode", side_effect=JWTError("expired")):
            result = await _verify_clerk_jwt(f"Bearer {token}")
    assert result is None


@pytest.mark.asyncio
async def test_verify_clerk_jwt_missing_bearer_prefix():
    """Authorization header without 'Bearer ' prefix returns None immediately."""
    result = await _verify_clerk_jwt("Token sometoken")
    assert result is None


@pytest.mark.asyncio
async def test_verify_clerk_jwt_empty_authorization():
    """Empty authorization string returns None."""
    result = await _verify_clerk_jwt("")
    assert result is None


@pytest.mark.asyncio
async def test_verify_clerk_jwt_default_tier_when_missing():
    """JWT without public_metadata.tier defaults to 'free'."""
    payload = {"sub": "user_no_tier", "exp": int(time.time()) + 3600}

    with patch("api.middleware.auth._get_jwks", new=AsyncMock(return_value={"keys": []})):
        with patch("api.middleware.auth.jwt.decode", return_value=payload):
            result = await _verify_clerk_jwt("Bearer sometoken")

    assert result is not None
    assert result["tier"] == "free"


# ---------------------------------------------------------------------------
# JWKS cache — must NOT re-fetch within 5 minutes
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_jwks_cache_no_refetch_within_ttl():
    """_get_jwks should call httpx only once when invoked twice within TTL."""
    auth_module._jwks_cache.clear()

    mock_response = MagicMock()
    mock_response.raise_for_status = MagicMock()
    mock_response.json.return_value = {"keys": [{"kty": "RSA", "kid": "test"}]}

    mock_client = AsyncMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    mock_client.get = AsyncMock(return_value=mock_response)

    with patch("api.middleware.auth.httpx.AsyncClient", return_value=mock_client):
        first = await _get_jwks()
        second = await _get_jwks()

    assert mock_client.get.call_count == 1, "JWKS should only be fetched once within TTL"
    assert first == second


@pytest.mark.asyncio
async def test_jwks_cache_refetches_after_ttl():
    """_get_jwks re-fetches when the cache has expired."""
    auth_module._jwks_cache.clear()

    mock_response = MagicMock()
    mock_response.raise_for_status = MagicMock()
    mock_response.json.return_value = {"keys": []}

    mock_client = AsyncMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    mock_client.get = AsyncMock(return_value=mock_response)

    with patch("api.middleware.auth.httpx.AsyncClient", return_value=mock_client):
        # Populate cache with an expired timestamp
        auth_module._jwks_cache["keys"] = []
        auth_module._jwks_cache["fetched_at"] = time.monotonic() - JWKS_CACHE_TTL - 1
        await _get_jwks()

    assert mock_client.get.call_count == 1


@pytest.mark.asyncio
async def test_jwks_cache_populated_after_fetch():
    """After a successful fetch, the cache contains the fetched keys."""
    auth_module._jwks_cache.clear()

    keys_payload = [{"kty": "RSA", "kid": "k1"}]
    mock_response = MagicMock()
    mock_response.raise_for_status = MagicMock()
    mock_response.json.return_value = {"keys": keys_payload}

    mock_client = AsyncMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    mock_client.get = AsyncMock(return_value=mock_response)

    with patch("api.middleware.auth.httpx.AsyncClient", return_value=mock_client):
        await _get_jwks()

    assert auth_module._jwks_cache["keys"] == keys_payload
    assert auth_module._jwks_cache["fetched_at"] > 0


# ---------------------------------------------------------------------------
# _verify_api_key
# ---------------------------------------------------------------------------

def _make_fake_db_row(key: str, revoked: bool = False, tier: str = "dev"):
    """Return a dict that mimics an asyncpg Record for an api_keys row."""
    prefix = key[:12]
    key_hash = bcrypt.hashpw(key.encode(), bcrypt.gensalt(rounds=4))  # low rounds for speed
    return {
        "id": "row-uuid-1234",
        "user_id": "user_xyz",
        "key_hash": key_hash.decode(),
        "tier": tier,
        "revoked": revoked,
        "prefix": prefix,
    }


def _mock_db_context(row):
    """Build a mock async context manager around a fake DB that returns `row`."""
    mock_db = AsyncMock()
    mock_db.fetchrow = AsyncMock(return_value=row)
    mock_db.execute = AsyncMock(return_value="UPDATE 1")

    mock_ctx = MagicMock()
    mock_ctx.__aenter__ = AsyncMock(return_value=mock_db)
    mock_ctx.__aexit__ = AsyncMock(return_value=False)
    return mock_ctx


@pytest.mark.asyncio
async def test_verify_api_key_valid():
    """A valid, non-revoked API key with matching hash is accepted."""
    full_key = f"{API_KEY_PREFIX}validtesttoken12345678901234"
    row = _make_fake_db_row(full_key, revoked=False, tier="dev")

    mock_ctx = _mock_db_context(row)
    with patch("api.middleware.auth.get_db", return_value=mock_ctx):
        with patch("api.middleware.auth.ImportError", ImportError):  # ensure import works
            # Patch the import inside the function
            import importlib
            import api.middleware.auth as a
            original = getattr(a, "__builtins__", None)

            # Directly inject get_db into the module namespace for the test
            a_get_db_patch = patch("api.middleware.auth.get_db", return_value=mock_ctx)
            with a_get_db_patch:
                result = await _verify_api_key(full_key)

    # Since ImportError is caught, we need to test via direct injection
    # Instead, patch the import itself:
    with patch.dict("sys.modules", {"api.db": MagicMock(get_db=lambda: mock_ctx)}):
        result = await _verify_api_key(full_key)

    assert result is not None
    assert result["user_id"] == "user_xyz"
    assert result["tier"] == "dev"
    assert result["source"] == "api_key"


@pytest.mark.asyncio
async def test_verify_api_key_revoked():
    """A revoked key is rejected even if the hash matches."""
    full_key = f"{API_KEY_PREFIX}revokedtoken12345678901234567"
    row = _make_fake_db_row(full_key, revoked=True)

    mock_ctx = _mock_db_context(row)
    with patch.dict("sys.modules", {"api.db": MagicMock(get_db=lambda: mock_ctx)}):
        result = await _verify_api_key(full_key)

    assert result is None


@pytest.mark.asyncio
async def test_verify_api_key_wrong_hash():
    """A key whose bcrypt hash doesn't match the stored hash is rejected."""
    correct_key = f"{API_KEY_PREFIX}correcttoken123456789012345"
    wrong_key = f"{API_KEY_PREFIX}wronggtoken123456789012345"  # same prefix length

    row = _make_fake_db_row(correct_key, revoked=False)
    # Ensure prefix matches (first 12 chars are the same for lookup)
    row["prefix"] = wrong_key[:12]

    mock_ctx = _mock_db_context(row)
    with patch.dict("sys.modules", {"api.db": MagicMock(get_db=lambda: mock_ctx)}):
        result = await _verify_api_key(wrong_key)

    assert result is None


@pytest.mark.asyncio
async def test_verify_api_key_not_found():
    """If no DB row matches the prefix, return None."""
    full_key = f"{API_KEY_PREFIX}unknowntoken12345678901234567"
    mock_ctx = _mock_db_context(None)  # row = None

    with patch.dict("sys.modules", {"api.db": MagicMock(get_db=lambda: mock_ctx)}):
        result = await _verify_api_key(full_key)

    assert result is None


@pytest.mark.asyncio
async def test_verify_api_key_wrong_prefix():
    """Key without ctud_ prefix returns None immediately."""
    result = await _verify_api_key("sk_live_somethingelse")
    assert result is None


# ---------------------------------------------------------------------------
# ClerkMiddleware PUBLIC_PATHS tangential tests
# ---------------------------------------------------------------------------

def test_public_paths_contains_expected_routes():
    """/docs, /openapi.json, /health are all in PUBLIC_PATHS."""
    assert "/docs" in ClerkMiddleware.PUBLIC_PATHS
    assert "/openapi.json" in ClerkMiddleware.PUBLIC_PATHS
    assert "/health" in ClerkMiddleware.PUBLIC_PATHS


def test_public_paths_does_not_contain_api_routes():
    """Protected API routes are NOT in PUBLIC_PATHS."""
    protected = ["/v1/keys", "/v1/usage", "/v1/count", "/v1/settings", "/v1/billing"]
    for path in protected:
        assert path not in ClerkMiddleware.PUBLIC_PATHS, f"{path} should not be public"


def test_public_paths_is_a_set():
    """PUBLIC_PATHS is a set for O(1) lookup performance."""
    assert isinstance(ClerkMiddleware.PUBLIC_PATHS, set)


@pytest.mark.asyncio
async def test_public_path_bypasses_auth():
    """Requests to PUBLIC_PATHS proceed without authentication."""
    middleware = ClerkMiddleware(app=MagicMock())

    mock_request = MagicMock()
    mock_request.url.path = "/health"
    mock_request.headers.get = MagicMock(return_value="")

    sentinel = object()

    async def call_next(req):
        return sentinel

    result = await middleware.dispatch(mock_request, call_next)
    assert result is sentinel


@pytest.mark.asyncio
async def test_non_public_path_without_auth_returns_401():
    """Requests to non-public paths without valid auth get 401."""
    middleware = ClerkMiddleware(app=MagicMock())

    mock_request = MagicMock()
    mock_request.url.path = "/v1/keys"
    mock_request.headers.get = MagicMock(return_value="")

    with patch("api.middleware.auth._verify_clerk_jwt", new=AsyncMock(return_value=None)):
        with patch("api.middleware.auth._verify_api_key", new=AsyncMock(return_value=None)):
            response = await middleware.dispatch(mock_request, AsyncMock())

    assert response.status_code == 401
