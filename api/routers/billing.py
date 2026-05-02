from fastapi import APIRouter, Header, HTTPException, Request, status
from pydantic import BaseModel
from enum import Enum
from datetime import datetime, timezone
import calendar

router = APIRouter()


# ---------------------------------------------------------------------------
# Domain types
# ---------------------------------------------------------------------------

class Tier(str, Enum):
    FREE       = "free"
    DEV        = "dev"
    PRO        = "pro"
    TEAM       = "team"
    ENTERPRISE = "enterprise"


TIER_LIMITS: dict["Tier", int | None] = {
    Tier.FREE:       1_000,
    Tier.DEV:        50_000,
    Tier.PRO:        500_000,
    Tier.TEAM:       5_000_000,
    Tier.ENTERPRISE: None,
}


class BillingStatus(BaseModel):
    tier: Tier
    period_start: str
    period_end: str
    events_logged: int
    events_limit: int | None    # None = unlimited


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/status", response_model=BillingStatus)
async def get_billing_status(request: Request):
    """Return the authenticated user's current tier, period bounds, and usage."""
    from api.services.rate_limiter import get_current_usage

    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="not authenticated")

    user_id: str = user["user_id"]
    tier_raw: str = user.get("tier", Tier.FREE.value)
    try:
        tier = Tier(tier_raw)
    except ValueError:
        tier = Tier.FREE

    now = datetime.now(timezone.utc)
    year, month = now.year, now.month
    last_day = calendar.monthrange(year, month)[1]

    period_start = f"{year}-{month:02d}-01"
    period_end   = f"{year}-{month:02d}-{last_day:02d}"

    events_logged = await get_current_usage(user_id)
    events_limit  = TIER_LIMITS[tier]

    return BillingStatus(
        tier=tier,
        period_start=period_start,
        period_end=period_end,
        events_logged=events_logged,
        events_limit=events_limit,
    )


@router.post("/webhook")
async def stripe_webhook(
    request: Request,
    stripe_signature: str = Header(..., alias="stripe-signature"),
):
    """Stripe webhook — updates user tier on subscription events."""
    from api.services.billing import handle_stripe_webhook
    from stripe import WebhookSignatureVerificationError

    payload = await request.body()

    try:
        result = await handle_stripe_webhook(payload, stripe_signature)
    except WebhookSignatureVerificationError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Stripe signature",
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        )

    return result
