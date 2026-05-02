from fastapi import APIRouter, Request
from pydantic import BaseModel
from enum import Enum

router = APIRouter()


class Tier(str, Enum):
    FREE       = "free"
    DEV        = "dev"
    PRO        = "pro"
    TEAM       = "team"
    ENTERPRISE = "enterprise"


class BillingStatus(BaseModel):
    tier: Tier
    period_start: str
    period_end: str
    events_logged: int
    events_limit: int | None    # None = unlimited


@router.get("/status", response_model=BillingStatus)
async def get_billing_status(request: Request):
    raise NotImplementedError


@router.post("/webhook")
async def stripe_webhook(request: Request):
    """Stripe webhook — updates user tier on subscription events."""
    raise NotImplementedError
