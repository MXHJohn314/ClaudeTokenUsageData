from pydantic import BaseModel, EmailStr
from enum import Enum


class NotificationChannel(str, Enum):
    SMS   = "sms"
    EMAIL = "email"
    BOTH  = "both"
    NONE  = "none"


class BudgetAlert(BaseModel):
    threshold_usd: float
    channel: NotificationChannel
    active: bool = True


class UserSettings(BaseModel):
    notification_channel: NotificationChannel = NotificationChannel.EMAIL
    email: EmailStr | None = None
    phone: str | None = None               # E.164 format
    budget_alerts: list[BudgetAlert] = []
    timezone: str = "America/Denver"
    anthropic_key_stored: bool = False     # never return the key itself
