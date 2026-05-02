import secrets
import uuid
import bcrypt
from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel
from datetime import datetime

router = APIRouter()

API_KEY_PREFIX = "ctud_"
BCRYPT_WORK_FACTOR = 12
# Prefix stored in DB = first 12 chars of full key (e.g. "ctud_XXXXXXX")
PREFIX_LENGTH = 12


class APIKey(BaseModel):
    id: str
    prefix: str          # first 12 chars only — never return full key
    label: str
    created_at: datetime
    last_used: datetime | None


class CreateKeyRequest(BaseModel):
    label: str


class CreateKeyResponse(APIKey):
    key: str             # only returned once at creation


@router.post("", response_model=CreateKeyResponse)
async def create_key(body: CreateKeyRequest, request: Request):
    """Generate a ctud_ prefixed API key. Stored as bcrypt hash."""
    user = request.state.user
    user_id = user["user_id"]

    # Generate key: "ctud_" + url-safe random token
    raw_token = secrets.token_urlsafe(32)
    full_key = f"{API_KEY_PREFIX}{raw_token}"

    prefix = full_key[:PREFIX_LENGTH]
    key_hash = bcrypt.hashpw(full_key.encode(), bcrypt.gensalt(rounds=BCRYPT_WORK_FACTOR))
    key_id = str(uuid.uuid4())
    now = datetime.utcnow()

    from api.db import get_db
    async with get_db() as db:
        await db.execute(
            """
            INSERT INTO api_keys (id, user_id, prefix, key_hash, label, created_at, revoked)
            VALUES ($1, $2, $3, $4, $5, $6, FALSE)
            """,
            key_id,
            user_id,
            prefix,
            key_hash.decode(),
            body.label,
            now,
        )

    return CreateKeyResponse(
        id=key_id,
        prefix=prefix,
        label=body.label,
        created_at=now,
        last_used=None,
        key=full_key,  # returned exactly once
    )


@router.get("", response_model=list[APIKey])
async def list_keys(request: Request):
    """List user's non-revoked API keys. Never returns hashes or full keys."""
    user = request.state.user
    user_id = user["user_id"]

    from api.db import get_db
    async with get_db() as db:
        rows = await db.fetch(
            """
            SELECT id, prefix, label, created_at, last_used
            FROM api_keys
            WHERE user_id = $1 AND revoked = FALSE
            ORDER BY created_at DESC
            """,
            user_id,
        )

    return [
        APIKey(
            id=str(row["id"]),
            prefix=row["prefix"],
            label=row["label"],
            created_at=row["created_at"],
            last_used=row["last_used"],
        )
        for row in rows
    ]


@router.delete("/{key_id}")
async def revoke_key(key_id: str, request: Request):
    """Soft-delete: mark key revoked=True. Key is immediately rejected by middleware."""
    user = request.state.user
    user_id = user["user_id"]

    from api.db import get_db
    async with get_db() as db:
        result = await db.execute(
            """
            UPDATE api_keys
            SET revoked = TRUE
            WHERE id = $1 AND user_id = $2 AND revoked = FALSE
            """,
            key_id,
            user_id,
        )

    # asyncpg returns "UPDATE N" — check rows affected
    rows_affected = int(result.split()[-1]) if result else 0
    if rows_affected == 0:
        raise HTTPException(status_code=404, detail="Key not found or already revoked")

    return {"revoked": True, "key_id": key_id}
