import logging
from uuid import UUID
from fastapi import APIRouter, Request, Depends, HTTPException
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.settings import UserSettings, BudgetAlert, NotificationChannel
from api.models.orm import UserSettingsORM, BudgetAlertORM
from api.db import get_db
from api.services.notifications import notify_user

router = APIRouter()
logger = logging.getLogger(__name__)


async def get_user_id(request: Request) -> str:
    """Extract user_id from request state (set by auth middleware)."""
    user = getattr(request.state, "user", None)
    if not user or "user_id" not in user:
        raise HTTPException(status_code=401, detail="Unauthorized")
    return user["user_id"]


@router.get("", response_model=UserSettings)
async def get_settings(
    request: Request,
    db: AsyncSession = Depends(get_db)
):
    """Fetch user settings from database."""
    user_id = await get_user_id(request)

    stmt = select(UserSettingsORM).where(UserSettingsORM.user_id == user_id)
    result = await db.execute(stmt)
    settings_orm = result.scalar_one_or_none()

    if not settings_orm:
        # Return default settings for new users
        return UserSettings()

    return UserSettings(
        notification_channel=NotificationChannel(settings_orm.notification_channel),
        email=settings_orm.email,
        phone=settings_orm.phone,
        timezone=settings_orm.timezone,
        anthropic_key_stored=settings_orm.anthropic_key_stored,
        budget_alerts=[
            BudgetAlert(
                threshold_usd=alert["threshold_usd"],
                channel=NotificationChannel(alert["channel"]),
                active=alert.get("active", True)
            )
            for alert in (settings_orm.budget_alerts or [])
        ]
    )


@router.put("", response_model=UserSettings)
async def update_settings(
    body: UserSettings,
    request: Request,
    db: AsyncSession = Depends(get_db)
):
    """Upsert user settings and send confirmation if contact info changed."""
    user_id = await get_user_id(request)

    # Get existing settings to detect changes
    stmt = select(UserSettingsORM).where(UserSettingsORM.user_id == user_id)
    result = await db.execute(stmt)
    existing = result.scalar_one_or_none()

    # Track if contact info changed
    contact_changed = False
    if existing:
        if existing.phone != body.phone or existing.email != body.email:
            contact_changed = True
    else:
        contact_changed = bool(body.phone or body.email)

    # Prepare budget alerts as JSON
    budget_alerts_json = [
        {
            "threshold_usd": alert.threshold_usd,
            "channel": alert.channel,
            "active": alert.active
        }
        for alert in body.budget_alerts
    ]

    if existing:
        # Update existing
        existing.notification_channel = body.notification_channel
        existing.email = body.email
        existing.phone = body.phone
        existing.timezone = body.timezone
        existing.anthropic_key_stored = body.anthropic_key_stored
        existing.budget_alerts = budget_alerts_json
        await db.commit()
        await db.refresh(existing)
        settings_orm = existing
    else:
        # Create new
        settings_orm = UserSettingsORM(
            user_id=user_id,
            notification_channel=body.notification_channel,
            email=body.email,
            phone=body.phone,
            timezone=body.timezone,
            anthropic_key_stored=body.anthropic_key_stored,
            budget_alerts=budget_alerts_json
        )
        db.add(settings_orm)
        await db.commit()
        await db.refresh(settings_orm)

    # Send confirmation notification if contact info changed
    if contact_changed and body.notification_channel != NotificationChannel.NONE:
        await notify_user(
            body,
            subject="ClaudeTokenUsageData: Settings Updated",
            body="<h1>Settings Updated</h1><p>Your notification preferences have been updated.</p>"
        )

    return body


@router.post("/alerts", response_model=BudgetAlert)
async def create_alert(
    alert: BudgetAlert,
    request: Request,
    db: AsyncSession = Depends(get_db)
):
    """Create a new budget alert for the user."""
    user_id = await get_user_id(request)

    # Get or create user settings
    stmt = select(UserSettingsORM).where(UserSettingsORM.user_id == user_id)
    result = await db.execute(stmt)
    settings_orm = result.scalar_one_or_none()

    if not settings_orm:
        settings_orm = UserSettingsORM(user_id=user_id)
        db.add(settings_orm)

    # Add alert to budget_alerts list
    if settings_orm.budget_alerts is None:
        settings_orm.budget_alerts = []

    alert_dict = {
        "threshold_usd": alert.threshold_usd,
        "channel": alert.channel,
        "active": alert.active
    }
    settings_orm.budget_alerts.append(alert_dict)

    await db.commit()
    await db.refresh(settings_orm)

    return alert


@router.delete("/alerts/{alert_id}")
async def delete_alert(
    alert_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db)
):
    """Delete a budget alert by ID."""
    user_id = await get_user_id(request)

    stmt = select(UserSettingsORM).where(UserSettingsORM.user_id == user_id)
    result = await db.execute(stmt)
    settings_orm = result.scalar_one_or_none()

    if not settings_orm:
        raise HTTPException(status_code=404, detail="Settings not found")

    # Filter out the alert (we use index-based deletion since we don't have IDs in JSON)
    try:
        alert_idx = int(alert_id)
        if 0 <= alert_idx < len(settings_orm.budget_alerts or []):
            settings_orm.budget_alerts.pop(alert_idx)
            await db.commit()
            return {"detail": "Alert deleted"}
    except (ValueError, IndexError):
        raise HTTPException(status_code=404, detail="Alert not found")

    raise HTTPException(status_code=404, detail="Alert not found")
