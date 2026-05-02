import os
import httpx
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from jose import jwt, JWTError

CLERK_JWKS_URL = "https://api.clerk.com/v1/jwks"
API_KEY_PREFIX = "ctud_"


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


async def _verify_clerk_jwt(authorization: str) -> dict | None:
    if not authorization.startswith("Bearer "):
        return None
    token = authorization.removeprefix("Bearer ")
    try:
        async with httpx.AsyncClient() as client:
            jwks = (await client.get(CLERK_JWKS_URL)).json()
        payload = jwt.decode(token, jwks, algorithms=["RS256"])
        return {"user_id": payload["sub"], "source": "clerk"}
    except JWTError:
        return None


async def _verify_api_key(key: str) -> dict | None:
    # stub — agent will implement DB lookup + hash comparison
    return None
