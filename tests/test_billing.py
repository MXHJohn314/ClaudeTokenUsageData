"""Tests for api.services.billing and api.routers.billing"""

import json
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

import stripe

from api.routers.billing import Tier, TIER_LIMITS


# ---------------------------------------------------------------------------
# Tangential tests for the Tier enum (3 required)
# ---------------------------------------------------------------------------

def test_tier_enum_values_are_strings():
    """All Tier members are str subclasses (used directly in JSON responses)."""
    for member in Tier:
        assert isinstance(member.value, str)


def test_tier_enum_has_exactly_five_members():
    assert len(Tier) == 5


def test_tier_enum_free_value_is_lowercase_free():
    assert Tier.FREE.value == "free"


def test_tier_enum_enterprise_value():
    assert Tier.ENTERPRISE.value == "enterprise"


def test_tier_enum_roundtrip_from_string():
    """Tier(tier.value) should return the same member."""
    for member in Tier:
        assert Tier(member.value) is member


# ---------------------------------------------------------------------------
# Stripe webhook signature verification
# ---------------------------------------------------------------------------

def _make_stripe_event(event_type: str, data: dict) -> dict:
    return {
        "type": event_type,
        "data": {"object": data},
    }


def _build_subscription(customer_id: str, price_id: str) -> dict:
    return {
        "id": "sub_test",
        "customer": customer_id,
        "items": {
            "data": [
                {"price": {"id": price_id}}
            ]
        },
    }


class TestWebhookSignatureVerification:
    """handle_stripe_webhook must reject unsigned / tampered payloads."""

    @pytest.mark.asyncio
    async def test_rejects_invalid_signature(self):
        from api.services.billing import handle_stripe_webhook

        with patch.dict("os.environ", {"STRIPE_WEBHOOK_SECRET": "whsec_test"}):
            with patch("api.services.billing.STRIPE_WEBHOOK_SECRET", "whsec_test"):
                with pytest.raises(stripe.WebhookSignatureVerificationError):
                    await handle_stripe_webhook(
                        payload=b'{"type": "customer.subscription.updated"}',
                        sig="invalid_signature",
                    )

    @pytest.mark.asyncio
    async def test_rejects_empty_signature(self):
        from api.services.billing import handle_stripe_webhook

        with patch("api.services.billing.STRIPE_WEBHOOK_SECRET", "whsec_test"):
            with pytest.raises((stripe.WebhookSignatureVerificationError, Exception)):
                await handle_stripe_webhook(
                    payload=b'{}',
                    sig="",
                )

    @pytest.mark.asyncio
    async def test_raises_value_error_when_secret_not_configured(self):
        from api.services.billing import handle_stripe_webhook

        with patch("api.services.billing.STRIPE_WEBHOOK_SECRET", ""):
            with pytest.raises(ValueError, match="STRIPE_WEBHOOK_SECRET"):
                await handle_stripe_webhook(payload=b'{}', sig="t=1,v1=abc")

    @pytest.mark.asyncio
    async def test_accepts_valid_webhook_event(self):
        """A correctly signed event should be processed without error."""
        from api.services.billing import handle_stripe_webhook

        subscription = _build_subscription("cus_abc", "price_dev_id")
        event = _make_stripe_event("customer.subscription.updated", subscription)
        payload = json.dumps(event).encode()

        price_map_env = {"STRIPE_PRICE_DEV": "price_dev_id"}

        with patch("api.services.billing.STRIPE_WEBHOOK_SECRET", "whsec_test"), \
             patch("stripe.Webhook.construct_event", return_value=event), \
             patch.dict("os.environ", price_map_env), \
             patch("api.services.billing._update_user_tier", new=AsyncMock()):
            result = await handle_stripe_webhook(payload=payload, sig="t=1,v1=sig")

        assert result["status"] == "updated"
        assert result["tier"] == "dev"


# ---------------------------------------------------------------------------
# subscription.updated → tier mapping
# ---------------------------------------------------------------------------

class TestSubscriptionUpdated:

    @pytest.mark.asyncio
    async def test_maps_dev_price_id_to_dev_tier(self):
        from api.services.billing import handle_stripe_webhook

        subscription = _build_subscription("cus_1", "price_dev_123")
        event = _make_stripe_event("customer.subscription.updated", subscription)
        payload = json.dumps(event).encode()

        with patch("stripe.Webhook.construct_event", return_value=event), \
             patch("api.services.billing.STRIPE_WEBHOOK_SECRET", "whsec_test"), \
             patch.dict("os.environ", {"STRIPE_PRICE_DEV": "price_dev_123"}), \
             patch("api.services.billing._update_user_tier", new=AsyncMock()) as mock_update:
            result = await handle_stripe_webhook(payload=payload, sig="t=1,v1=x")

        assert result["tier"] == Tier.DEV.value
        mock_update.assert_awaited_once_with("cus_1", Tier.DEV)

    @pytest.mark.asyncio
    async def test_maps_pro_price_id_to_pro_tier(self):
        from api.services.billing import handle_stripe_webhook

        subscription = _build_subscription("cus_2", "price_pro_xyz")
        event = _make_stripe_event("customer.subscription.updated", subscription)
        payload = json.dumps(event).encode()

        with patch("stripe.Webhook.construct_event", return_value=event), \
             patch("api.services.billing.STRIPE_WEBHOOK_SECRET", "whsec_test"), \
             patch.dict("os.environ", {"STRIPE_PRICE_PRO": "price_pro_xyz"}), \
             patch("api.services.billing._update_user_tier", new=AsyncMock()) as mock_update:
            result = await handle_stripe_webhook(payload=payload, sig="t=1,v1=x")

        assert result["tier"] == Tier.PRO.value
        mock_update.assert_awaited_once_with("cus_2", Tier.PRO)

    @pytest.mark.asyncio
    async def test_maps_team_price_id_to_team_tier(self):
        from api.services.billing import handle_stripe_webhook

        subscription = _build_subscription("cus_3", "price_team_abc")
        event = _make_stripe_event("customer.subscription.updated", subscription)
        payload = json.dumps(event).encode()

        with patch("stripe.Webhook.construct_event", return_value=event), \
             patch("api.services.billing.STRIPE_WEBHOOK_SECRET", "whsec_test"), \
             patch.dict("os.environ", {"STRIPE_PRICE_TEAM": "price_team_abc"}), \
             patch("api.services.billing._update_user_tier", new=AsyncMock()) as mock_update:
            result = await handle_stripe_webhook(payload=payload, sig="t=1,v1=x")

        assert result["tier"] == Tier.TEAM.value

    @pytest.mark.asyncio
    async def test_maps_enterprise_price_id_to_enterprise_tier(self):
        from api.services.billing import handle_stripe_webhook

        subscription = _build_subscription("cus_4", "price_ent_999")
        event = _make_stripe_event("customer.subscription.updated", subscription)
        payload = json.dumps(event).encode()

        with patch("stripe.Webhook.construct_event", return_value=event), \
             patch("api.services.billing.STRIPE_WEBHOOK_SECRET", "whsec_test"), \
             patch.dict("os.environ", {"STRIPE_PRICE_ENTERPRISE": "price_ent_999"}), \
             patch("api.services.billing._update_user_tier", new=AsyncMock()) as mock_update:
            result = await handle_stripe_webhook(payload=payload, sig="t=1,v1=x")

        assert result["tier"] == Tier.ENTERPRISE.value

    @pytest.mark.asyncio
    async def test_unknown_price_id_returns_unknown_price_status(self):
        from api.services.billing import handle_stripe_webhook

        subscription = _build_subscription("cus_5", "price_unknown")
        event = _make_stripe_event("customer.subscription.updated", subscription)
        payload = json.dumps(event).encode()

        with patch("stripe.Webhook.construct_event", return_value=event), \
             patch("api.services.billing.STRIPE_WEBHOOK_SECRET", "whsec_test"), \
             patch.dict("os.environ", {}, clear=False), \
             patch("api.services.billing._build_price_map", return_value={}), \
             patch("api.services.billing._update_user_tier", new=AsyncMock()):
            result = await handle_stripe_webhook(payload=payload, sig="t=1,v1=x")

        assert result["status"] == "unknown_price"

    @pytest.mark.asyncio
    async def test_subscription_deleted_downgrades_to_free(self):
        from api.services.billing import handle_stripe_webhook

        subscription = {"id": "sub_del", "customer": "cus_6"}
        event = _make_stripe_event("customer.subscription.deleted", subscription)
        payload = json.dumps(event).encode()

        with patch("stripe.Webhook.construct_event", return_value=event), \
             patch("api.services.billing.STRIPE_WEBHOOK_SECRET", "whsec_test"), \
             patch("api.services.billing._update_user_tier", new=AsyncMock()) as mock_update:
            result = await handle_stripe_webhook(payload=payload, sig="t=1,v1=x")

        assert result["tier"] == Tier.FREE.value
        mock_update.assert_awaited_once_with("cus_6", Tier.FREE)

    @pytest.mark.asyncio
    async def test_unhandled_event_type_returns_ignored(self):
        from api.services.billing import handle_stripe_webhook

        event = {"type": "invoice.paid", "data": {"object": {}}}
        payload = json.dumps(event).encode()

        with patch("stripe.Webhook.construct_event", return_value=event), \
             patch("api.services.billing.STRIPE_WEBHOOK_SECRET", "whsec_test"):
            result = await handle_stripe_webhook(payload=payload, sig="t=1,v1=x")

        assert result["status"] == "ignored"
        assert result["event_type"] == "invoice.paid"


# ---------------------------------------------------------------------------
# Router-level: 429 when limit exceeded (integration-style)
# ---------------------------------------------------------------------------

class TestBillingRouterIntegration:

    @pytest.mark.asyncio
    async def test_billing_status_returns_correct_structure(self):
        """GET /status returns BillingStatus fields."""
        from fastapi.testclient import TestClient
        from fastapi import FastAPI
        from api.routers.billing import router

        app = FastAPI()
        app.include_router(router, prefix="/v1/billing")

        def _set_user(request, call_next):
            from starlette.responses import Response
            request.state.user = {"user_id": "u_test", "tier": "free"}
            import asyncio
            return call_next(request)

        with patch("api.services.rate_limiter.get_current_usage", new=AsyncMock(return_value=5)):
            with TestClient(app) as client:
                # Inject auth state manually via middleware override
                app.state.test_user = {"user_id": "u_test", "tier": "free"}

                # Manually set request state via a middleware
                from starlette.middleware.base import BaseHTTPMiddleware

                class FakeAuthMiddleware(BaseHTTPMiddleware):
                    async def dispatch(self, request, call_next):
                        request.state.user = {"user_id": "u_test", "tier": "free"}
                        return await call_next(request)

                app.add_middleware(FakeAuthMiddleware)
                response = client.get("/v1/billing/status")

        assert response.status_code == 200
        data = response.json()
        assert "tier" in data
        assert "events_logged" in data
        assert "events_limit" in data
        assert data["tier"] == "free"
        assert data["events_limit"] == 1_000

    @pytest.mark.asyncio
    async def test_webhook_endpoint_rejects_invalid_stripe_sig(self):
        """POST /webhook with bad sig → 400."""
        from fastapi.testclient import TestClient
        from fastapi import FastAPI
        from starlette.middleware.base import BaseHTTPMiddleware
        from api.routers.billing import router

        app = FastAPI()

        class FakeAuth(BaseHTTPMiddleware):
            async def dispatch(self, request, call_next):
                request.state.user = {"user_id": "u_wh", "tier": "free"}
                return await call_next(request)

        app.add_middleware(FakeAuth)
        app.include_router(router, prefix="/v1/billing")

        with patch("api.services.billing.STRIPE_WEBHOOK_SECRET", "whsec_test"), \
             patch("stripe.Webhook.construct_event",
                   side_effect=stripe.WebhookSignatureVerificationError("bad sig", http_body=b"", http_status=400, json_body={}, headers={})):
            with TestClient(app) as client:
                response = client.post(
                    "/v1/billing/webhook",
                    content=b'{"type":"test"}',
                    headers={"stripe-signature": "bad_sig"},
                )

        assert response.status_code == 400

    def test_rate_limit_429_when_check_and_increment_false(self):
        """A request that hits the rate limiter dependency returns 429."""
        from fastapi.testclient import TestClient
        from fastapi import FastAPI, Depends
        from starlette.middleware.base import BaseHTTPMiddleware
        from api.services.rate_limiter import require_within_limit

        app = FastAPI()

        class FakeAuth(BaseHTTPMiddleware):
            async def dispatch(self, request, call_next):
                request.state.user = {"user_id": "u_over", "tier": "free"}
                return await call_next(request)

        app.add_middleware(FakeAuth)

        @app.get("/protected", dependencies=[Depends(require_within_limit)])
        async def protected():
            return {"ok": True}

        with patch(
            "api.services.rate_limiter.check_and_increment",
            new=AsyncMock(return_value=False),
        ):
            with TestClient(app, raise_server_exceptions=False) as client:
                response = client.get("/protected")

        assert response.status_code == 429
