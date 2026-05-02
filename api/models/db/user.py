"""User ORM model."""

import uuid
from datetime import datetime, timezone
from enum import Enum as PyEnum

from sqlalchemy import DateTime, Enum, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from api.models.db.base import Base


class UserTier(str, PyEnum):
    free = "free"
    dev = "dev"
    pro = "pro"
    team = "team"
    enterprise = "enterprise"


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    clerk_user_id: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    tier: Mapped[UserTier] = mapped_column(
        Enum(UserTier, name="usertier"), nullable=False, default=UserTier.free
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    # Relationships
    usage_events: Mapped[list["UsageEvent"]] = relationship(  # noqa: F821
        "UsageEvent", back_populates="user", cascade="all, delete-orphan"
    )
    api_keys: Mapped[list["APIKey"]] = relationship(  # noqa: F821
        "APIKey", back_populates="user", cascade="all, delete-orphan"
    )
    settings: Mapped["UserSettings | None"] = relationship(  # noqa: F821
        "UserSettings", back_populates="user", cascade="all, delete-orphan", uselist=False
    )
    budget_alerts: Mapped[list["BudgetAlert"]] = relationship(  # noqa: F821
        "BudgetAlert", back_populates="user", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<User id={self.id} clerk={self.clerk_user_id} tier={self.tier}>"
