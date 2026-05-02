"""
Tests for api/routers/keys.py

Covers:
- POST /v1/keys: generates ctud_ prefixed key, full key returned once only
- GET /v1/keys: returns prefix only, never hash or full key
- DELETE /v1/keys/{key_id}: soft-delete (revoked=True), 404 on missing key
- Full key is not present in subsequent GET responses
- bcrypt work factor = 12 (validated via gensalt rounds)
"""

import pytest
import bcrypt
import uuid
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

from api.routers.keys import (
    create_key,
    list_keys,
    revoke_key,
    CreateKeyRequest,
    API_KEY_PREFIX,
    BCRYPT_WORK_FACTOR,
    PREFIX_LENGTH,
)
from fastapi import HTTPException


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_request(user_id: str = "user_test_123") -> MagicMock:
    req = MagicMock()
    req.state.user = {"user_id": user_id, "tier": "dev", "source": "clerk"}
    return req


def _make_db_mock(execute_result="UPDATE 1", fetch_rows=None):
    mock_db = AsyncMock()
    mock_db.execute = AsyncMock(return_value=execute_result)
    mock_db.fetch = AsyncMock(return_value=fetch_rows or [])
    mock_db.fetchrow = AsyncMock(return_value=None)

    mock_ctx = MagicMock()
    mock_ctx.__aenter__ = AsyncMock(return_value=mock_db)
    mock_ctx.__aexit__ = AsyncMock(return_value=False)
    return mock_ctx, mock_db


# ---------------------------------------------------------------------------
# POST /v1/keys
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_create_key_has_ctud_prefix():
    """Generated key starts with 'ctud_'."""
    mock_ctx, _ = _make_db_mock()
    with patch.dict("sys.modules", {"api.db": MagicMock(get_db=lambda: mock_ctx)}):
        response = await create_key(CreateKeyRequest(label="test key"), _make_request())

    assert response.key.startswith(API_KEY_PREFIX)


@pytest.mark.asyncio
async def test_create_key_returns_full_key_once():
    """CreateKeyResponse includes the full key in the `key` field."""
    mock_ctx, _ = _make_db_mock()
    with patch.dict("sys.modules", {"api.db": MagicMock(get_db=lambda: mock_ctx)}):
        response = await create_key(CreateKeyRequest(label="my key"), _make_request())

    assert len(response.key) > len(API_KEY_PREFIX)
    assert response.key.startswith(API_KEY_PREFIX)


@pytest.mark.asyncio
async def test_create_key_prefix_field_is_first_12_chars():
    """The `prefix` field in the response is exactly the first 12 characters."""
    mock_ctx, _ = _make_db_mock()
    with patch.dict("sys.modules", {"api.db": MagicMock(get_db=lambda: mock_ctx)}):
        response = await create_key(CreateKeyRequest(label="prefix check"), _make_request())

    assert response.prefix == response.key[:PREFIX_LENGTH]
    assert len(response.prefix) == PREFIX_LENGTH


@pytest.mark.asyncio
async def test_create_key_stores_bcrypt_hash():
    """The key stored in DB is a bcrypt hash, not the plaintext key."""
    stored_calls = []

    mock_db = AsyncMock()

    async def capture_execute(query, *args):
        stored_calls.append(args)
        return None

    mock_db.execute = capture_execute
    mock_ctx = MagicMock()
    mock_ctx.__aenter__ = AsyncMock(return_value=mock_db)
    mock_ctx.__aexit__ = AsyncMock(return_value=False)

    with patch.dict("sys.modules", {"api.db": MagicMock(get_db=lambda: mock_ctx)}):
        response = await create_key(CreateKeyRequest(label="hash check"), _make_request())

    # The stored hash should be a valid bcrypt hash that verifies the full key
    assert len(stored_calls) == 1
    stored_args = stored_calls[0]
    # args: key_id, user_id, prefix, key_hash, label, now
    stored_hash = stored_args[3]  # 4th positional arg is key_hash
    assert stored_hash.startswith("$2b$")
    assert bcrypt.checkpw(response.key.encode(), stored_hash.encode())


@pytest.mark.asyncio
async def test_create_key_bcrypt_work_factor_is_12():
    """The bcrypt hash is generated with work factor 12."""
    assert BCRYPT_WORK_FACTOR == 12

    stored_calls = []

    mock_db = AsyncMock()

    async def capture_execute(query, *args):
        stored_calls.append(args)
        return None

    mock_db.execute = capture_execute
    mock_ctx = MagicMock()
    mock_ctx.__aenter__ = AsyncMock(return_value=mock_db)
    mock_ctx.__aexit__ = AsyncMock(return_value=False)

    with patch.dict("sys.modules", {"api.db": MagicMock(get_db=lambda: mock_ctx)}):
        await create_key(CreateKeyRequest(label="wf check"), _make_request())

    stored_hash = stored_calls[0][3]
    # bcrypt hash encodes the cost factor: $2b$12$...
    assert "$12$" in stored_hash


@pytest.mark.asyncio
async def test_create_key_last_used_is_none():
    """Newly created key has last_used=None."""
    mock_ctx, _ = _make_db_mock()
    with patch.dict("sys.modules", {"api.db": MagicMock(get_db=lambda: mock_ctx)}):
        response = await create_key(CreateKeyRequest(label="last used"), _make_request())

    assert response.last_used is None


@pytest.mark.asyncio
async def test_create_key_unique_ids():
    """Two sequential key creations produce different IDs."""
    mock_ctx1, _ = _make_db_mock()
    mock_ctx2, _ = _make_db_mock()

    get_db_calls = [mock_ctx1, mock_ctx2]
    call_count = {"n": 0}

    def rotating_get_db():
        c = call_count["n"]
        call_count["n"] += 1
        return get_db_calls[c % 2]

    with patch.dict("sys.modules", {"api.db": MagicMock(get_db=rotating_get_db)}):
        r1 = await create_key(CreateKeyRequest(label="k1"), _make_request())
        r2 = await create_key(CreateKeyRequest(label="k2"), _make_request())

    assert r1.id != r2.id
    assert r1.key != r2.key


# ---------------------------------------------------------------------------
# GET /v1/keys
# ---------------------------------------------------------------------------

def _make_row(key_id=None, prefix="ctud_test12", label="my key",
              created_at=None, last_used=None):
    row = MagicMock()
    row.__getitem__ = MagicMock(side_effect=lambda k: {
        "id": key_id or str(uuid.uuid4()),
        "prefix": prefix,
        "label": label,
        "created_at": created_at or datetime(2026, 1, 1),
        "last_used": last_used,
    }[k])
    return row


@pytest.mark.asyncio
async def test_list_keys_returns_prefix_only():
    """GET /v1/keys response items have a prefix field, no `key` or `key_hash`."""
    rows = [_make_row(prefix="ctud_test12", label="test")]
    mock_ctx, _ = _make_db_mock(fetch_rows=rows)

    with patch.dict("sys.modules", {"api.db": MagicMock(get_db=lambda: mock_ctx)}):
        result = await list_keys(_make_request())

    assert len(result) == 1
    item = result[0]
    assert item.prefix == "ctud_test12"
    # Ensure there is no `key` attribute (full key) on the model
    assert not hasattr(item, "key")


@pytest.mark.asyncio
async def test_list_keys_never_returns_hash():
    """The list response model has no key_hash field."""
    from api.routers.keys import APIKey
    assert not hasattr(APIKey, "key_hash")
    assert "key_hash" not in APIKey.model_fields


@pytest.mark.asyncio
async def test_list_keys_empty_for_new_user():
    """A user with no keys gets an empty list."""
    mock_ctx, _ = _make_db_mock(fetch_rows=[])
    with patch.dict("sys.modules", {"api.db": MagicMock(get_db=lambda: mock_ctx)}):
        result = await list_keys(_make_request())
    assert result == []


@pytest.mark.asyncio
async def test_list_keys_multiple():
    """Multiple keys are returned in order."""
    rows = [
        _make_row(prefix="ctud_key0000", label="first"),
        _make_row(prefix="ctud_key1111", label="second"),
    ]
    mock_ctx, _ = _make_db_mock(fetch_rows=rows)

    with patch.dict("sys.modules", {"api.db": MagicMock(get_db=lambda: mock_ctx)}):
        result = await list_keys(_make_request())

    assert len(result) == 2
    assert result[0].prefix == "ctud_key0000"
    assert result[1].prefix == "ctud_key1111"


# ---------------------------------------------------------------------------
# DELETE /v1/keys/{key_id}
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_revoke_key_success():
    """Revoking an existing key returns revoked=True."""
    mock_ctx, _ = _make_db_mock(execute_result="UPDATE 1")
    with patch.dict("sys.modules", {"api.db": MagicMock(get_db=lambda: mock_ctx)}):
        result = await revoke_key("key-uuid-001", _make_request())

    assert result["revoked"] is True
    assert result["key_id"] == "key-uuid-001"


@pytest.mark.asyncio
async def test_revoke_key_not_found_raises_404():
    """Revoking a non-existent or already-revoked key raises 404."""
    mock_ctx, _ = _make_db_mock(execute_result="UPDATE 0")
    with patch.dict("sys.modules", {"api.db": MagicMock(get_db=lambda: mock_ctx)}):
        with pytest.raises(HTTPException) as exc_info:
            await revoke_key("nonexistent-key", _make_request())

    assert exc_info.value.status_code == 404


@pytest.mark.asyncio
async def test_revoke_key_is_soft_delete():
    """DELETE sets revoked=True, does not physically delete the row."""
    executed_queries = []

    mock_db = AsyncMock()

    async def capture_execute(query, *args):
        executed_queries.append(query)
        return "UPDATE 1"

    mock_db.execute = capture_execute
    mock_ctx = MagicMock()
    mock_ctx.__aenter__ = AsyncMock(return_value=mock_db)
    mock_ctx.__aexit__ = AsyncMock(return_value=False)

    with patch.dict("sys.modules", {"api.db": MagicMock(get_db=lambda: mock_ctx)}):
        await revoke_key("key-soft-delete", _make_request())

    assert len(executed_queries) == 1
    query = executed_queries[0].lower()
    assert "update" in query
    assert "revoked" in query
    assert "delete" not in query


# ---------------------------------------------------------------------------
# Integration-style: full key not visible after creation
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_full_key_only_in_create_response():
    """The full key appears in CreateKeyResponse.key but NOT in APIKey list items."""
    from api.routers.keys import CreateKeyResponse, APIKey

    # CreateKeyResponse has `key`
    assert "key" in CreateKeyResponse.model_fields

    # APIKey (list item) does NOT have `key`
    assert "key" not in APIKey.model_fields
