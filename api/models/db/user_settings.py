"""UserSettings ORM model."""

import uuid

from sqlalchemy import ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from api.models.db.base import Base


class UserSettings(Base):
    __tablename__ = "user_settings"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    notification_channel: Mapped[str] = mapped_column(
        String(16), nullable=False, default="email"
    )
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    timezone: Mapped[str] = mapped_column(
        String(64), nullable=False, default="America/Denver"
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="settings")  # noqa: F821

    def __repr__(self) -> str:
        return f"<UserSettings id={self.id} user_id={self.user_id}>"
