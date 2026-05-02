import time
import os
import httpx
import bcrypt
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from jose import jwt, JWTError

CLERK_JWKS_URL = os.getenv("CLERK_JWKS_URL", "https://api.clerk.com/v1/jwks")
API_KEY_PREFIX = "ctud_"
JWKS_CACHE_TTL = 300  # 5 minutes

# Module-level JWKS cache: {"keys": [...], "fetched_at": float}
_jwks_cache: dict = {}


class ClerkMiddleware(BaseHTTPMiddleware):
    PUBLIC_PATHS = {"/docs", "/openapi.json", "/health"}

    async def dispatch(self, request: Request, call_next):
        if request.url.path in self.PUBLIC_PATHS:
            return await call_next(request)

        api_key = request.headers.get("X-API-Key", "")
        if api_key.startswith(API_KEY_PREFIX):
            user = await _verify_api_key(api_key)
        else:
            user = await _verify_clerk_jwt(request.headers.get("Authorization", ""))

        if not user:
            return JSONResponse({"error": "unauthorized"}, status_code=401)

        request.state.user = user
        return await call_next(request)


async def _get_jwks() -> dict:
    """Return cached JWKS, fetching from Clerk only if cache is stale."""
    now = time.monotonic()
    cached_at = _jwks_cache.get("fetched_at", 0.0)
    if now - cached_at < JWKS_CACHE_TTL and "keys" in _jwks_cache:
        return {"keys": _jwks_cache["keys"]}

    async with httpx.AsyncClient() as client:
        response = await client.get(CLERK_JWKS_URL)
        response.raise_for_status()
        jwks = response.json()

    _jwks_cache["keys"] = jwks.get("keys", [])
    _jwks_cache["fetched_at"] = now
    return jwks


async def _verify_clerk_jwt(authorization: str) -> dict | None:
    """Fetch Clerk JWKS (cached), verify RS256 JWT, return user dict."""
    if not authorization.startswith("Bearer "):
        return None
    token = authorization.removeprefix("Bearer ")
    try:
        jwks = await _get_jwks()
        payload = jwt.decode(token, jwks, algorithms=["RS256"])
        return {
            "user_id": payload["sub"],
            "tier": payload.get("public_metadata", {}).get("tier", "free"),
            "source": "clerk",
        }
    except (JWTError, Exception):
        return None


async def _verify_api_key(key: str) -> dict | None:
    """Look up key by prefix in DB, bcrypt verify, update last_used, return user dict."""
    if not key.startswith(API_KEY_PREFIX):
        return None

    # The prefix stored in DB is the first 12 characters of the full key
    prefix = key[:12]

    try:
        from api.db import get_db
        async with get_db() as db:
            row = await db.fetchrow(
                """
                SELECT id, user_id, key_hash, tier, revoked
                FROM api_keys
                WHERE prefix = $1
                """,
                prefix,
            )

        if row is None:
            return None

        if row["revoked"]:
            return None

        key_bytes = key.encode()
        stored_hash = row["key_hash"]
        if isinstance(stored_hash, str):
            stored_hash = stored_hash.encode()

        if not bcrypt.checkpw(key_bytes, stored_hash):
            return None

        # Update last_used timestamp (fire-and-forget; failures are non-fatal)
        try:
            async with get_db() as db:
                await db.execute(
                    "UPDATE api_keys SET last_used = NOW() WHERE id = $1",
                    row["id"],
                )
        except Exception:
            pass

        return {
            "user_id": row["user_id"],
            "tier": row.get("tier", "free"),
            "source": "api_key",
            "key_id": str(row["id"]),
        }
    except ImportError:
        # db module not yet available (e.g. during unit tests that mock it)
        return None
