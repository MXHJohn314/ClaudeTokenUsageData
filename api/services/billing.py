"""Stripe integration — webhook handling and tier management."""

import os
import logging
from typing import Optional

import stripe
from stripe import WebhookSignatureVerificationError

from api.routers.billing import Tier

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Stripe price-ID → Tier mapping (read from env at import time)
# ---------------------------------------------------------------------------

def _build_price_map() -> dict[str, Tier]:
    """Return a mapping of Stripe price IDs to internal Tier values.

    Environment variables:
        STRIPE_PRICE_FREE       (optional — free tier needs no Stripe price)
        STRIPE_PRICE_DEV
        STRIPE_PRICE_PRO
        STRIPE_PRICE_TEAM
        STRIPE_PRICE_ENTERPRISE
    """
    mapping: dict[str, Tier] = {}
    env_map = {
        "STRIPE_PRICE_FREE":       Tier.FREE,
        "STRIPE_PRICE_DEV":        Tier.DEV,
        "STRIPE_PRICE_PRO":        Tier.PRO,
        "STRIPE_PRICE_TEAM":       Tier.TEAM,
        "STRIPE_PRICE_ENTERPRISE": Tier.ENTERPRISE,
    }
    for env_var, tier in env_map.items():
        price_id = os.getenv(env_var)
        if price_id:
            mapping[price_id] = tier
    return mapping


STRIPE_WEBHOOK_SECRET: str = os.getenv("STRIPE_WEBHOOK_SECRET", "")
STRIPE_API_KEY: str = os.getenv("STRIPE_API_KEY", "")

if STRIPE_API_KEY:
    stripe.api_key = STRIPE_API_KEY


# ---------------------------------------------------------------------------
# DB stub — replace with real DB layer when available
# ---------------------------------------------------------------------------

async def _update_user_tier(stripe_customer_id: str, tier: Tier) -> None:
    """Persist the new tier for a Stripe customer.

    This is a stub; the DB agent will implement the real update.
    """
    logger.info(
        "Updating tier for Stripe customer %s to %s",
        stripe_customer_id,
        tier.value,
    )


async def _get_user_tier_by_customer(stripe_customer_id: str) -> Optional[Tier]:
    """Look up a user's current tier by Stripe customer ID.

    Stub — returns None (will be implemented by DB agent).
    """
    return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def handle_stripe_webhook(payload: bytes, sig: str) -> dict:
    """Verify Stripe signature and process subscription lifecycle events.

    Args:
        payload: Raw request body bytes.
        sig:     Value of the ``Stripe-Signature`` HTTP header.

    Returns:
        A dict describing what action (if any) was taken.

    Raises:
        stripe.WebhookSignatureVerificationError: If the signature is invalid.
        ValueError: If the webhook secret is not configured.
    """
    if not STRIPE_WEBHOOK_SECRET:
        raise ValueError("STRIPE_WEBHOOK_SECRET is not configured")

    # Raises WebhookSignatureVerificationError on bad sig
    event = stripe.Webhook.construct_event(
        payload=payload,
        sig_header=sig,
        secret=STRIPE_WEBHOOK_SECRET,
    )

    event_type: str = event["type"]
    logger.info("Stripe webhook received: %s", event_type)

    if event_type == "customer.subscription.updated":
        return await _handle_subscription_updated(event)

    if event_type == "customer.subscription.deleted":
        return await _handle_subscription_deleted(event)

    # Unhandled event — acknowledge without error
    return {"status": "ignored", "event_type": event_type}


async def _handle_subscription_updated(event: dict) -> dict:
    """Map the active price ID to a tier and persist it."""
    price_map = _build_price_map()
    subscription = event["data"]["object"]
    customer_id: str = subscription["customer"]

    # Pull the first item's price ID
    items = subscription.get("items", {}).get("data", [])
    if not items:
        logger.warning("subscription.updated has no items: %s", subscription["id"])
        return {"status": "no_items", "customer": customer_id}

    price_id: str = items[0]["price"]["id"]
    tier: Optional[Tier] = price_map.get(price_id)

    if tier is None:
        logger.warning("Unknown price ID %s for customer %s", price_id, customer_id)
        return {"status": "unknown_price", "price_id": price_id}

    await _update_user_tier(customer_id, tier)
    return {"status": "updated", "customer": customer_id, "tier": tier.value}


async def _handle_subscription_deleted(event: dict) -> dict:
    """Downgrade the customer to free tier on cancellation."""
    subscription = event["data"]["object"]
    customer_id: str = subscription["customer"]

    await _update_user_tier(customer_id, Tier.FREE)
    return {"status": "downgraded", "customer": customer_id, "tier": Tier.FREE.value}
