from fastapi import APIRouter, Request
from pydantic import BaseModel
from datetime import datetime

router = APIRouter()


class APIKey(BaseModel):
    id: str
    prefix: str          # first 12 chars only — never store full key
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
    raise NotImplementedError


@router.get("", response_model=list[APIKey])
async def list_keys(request: Request):
    raise NotImplementedError


@router.delete("/{key_id}")
async def revoke_key(key_id: str, request: Request):
    raise NotImplementedError
