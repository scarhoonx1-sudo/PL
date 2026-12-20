"""Instagram account and isolated per-account settings models."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class IGAccount(Base):
    __tablename__ = "ig_accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    connection_method: Mapped[str] = mapped_column(
        String(32), default="session_id", nullable=False
    )  # session_id | credentials | graph_api
    integration_type: Mapped[str] = mapped_column(
        String(32), default="meta_graph", nullable=False
    )  # meta_graph | instagrapi
    encrypted_credentials: Mapped[str] = mapped_column(Text, default="", nullable=False)
    credential_hint: Mapped[str] = mapped_column(String(32), default="", nullable=False)

    connection_status: Mapped[str] = mapped_column(
        String(32), default="unverified", nullable=False
    )  # connected | disconnected | expired | challenge_required | error | unverified
    session_status: Mapped[str] = mapped_column(
        String(64), default="pending_verification", nullable=False
    )  # active | expired | challenge_required | missing | invalid | pending_verification
    last_error: Mapped[str] = mapped_column(Text, default="", nullable=False)
    reconnect_instructions: Mapped[str] = mapped_column(Text, default="", nullable=False)
    profile_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    settings: Mapped[AccountSettings] = relationship(
        "AccountSettings",
        back_populates="account",
        uselist=False,
        cascade="all, delete-orphan",
    )
    groups: Mapped[list] = relationship(
        "IGGroup",
        back_populates="account",
        cascade="all, delete-orphan",
    )
    tasks: Mapped[list] = relationship(
        "Task",
        back_populates="account",
        cascade="all, delete-orphan",
    )
    history: Mapped[list] = relationship(
        "MessageLog",
        back_populates="account",
        cascade="all, delete-orphan",
    )


class AccountSettings(Base):
    """Independent per-account configuration; never shared across accounts."""

    __tablename__ = "account_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("ig_accounts.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )

    # Messaging settings
    message_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    message_delay_sec: Mapped[float] = mapped_column(Float, default=5.0, nullable=False)
    messaging_mode: Mapped[str] = mapped_column(String(16), default="single", nullable=False)  # single | multi
    single_group_thread_id: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    message_repeat_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    auto_stop_on_error: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Rename settings (strictly separate from messaging)
    custom_group_name: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    rename_delay_sec: Mapped[float] = mapped_column(Float, default=10.0, nullable=False)
    rename_mode: Mapped[str] = mapped_column(String(16), default="single", nullable=False)  # single | multi
    rename_repeat_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    # Cooldown, scheduling & request limits
    cooldown_after_messages: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    cooldown_duration_sec: Mapped[float] = mapped_column(Float, default=60.0, nullable=False)
    max_requests_per_minute: Mapped[int] = mapped_column(Integer, default=12, nullable=False)
    schedule_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    schedule_start_time: Mapped[str] = mapped_column(String(8), default="", nullable=False)  # HH:MM UTC
    schedule_end_time: Mapped[str] = mapped_column(String(8), default="", nullable=False)  # HH:MM UTC

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    account: Mapped[IGAccount] = relationship("IGAccount", back_populates="settings")

    def to_dict(self) -> dict:
        return {
            "account_id": self.account_id,
            "message_text": self.message_text,
            "message_delay_sec": self.message_delay_sec,
            "messaging_mode": self.messaging_mode,
            "single_group_thread_id": self.single_group_thread_id,
            "message_repeat_count": self.message_repeat_count,
            "auto_stop_on_error": self.auto_stop_on_error,
            "custom_group_name": self.custom_group_name,
            "rename_delay_sec": self.rename_delay_sec,
            "rename_mode": self.rename_mode,
            "rename_repeat_count": self.rename_repeat_count,
            "cooldown_after_messages": self.cooldown_after_messages,
            "cooldown_duration_sec": self.cooldown_duration_sec,
            "max_requests_per_minute": self.max_requests_per_minute,
            "schedule_enabled": self.schedule_enabled,
            "schedule_start_time": self.schedule_start_time,
            "schedule_end_time": self.schedule_end_time,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
