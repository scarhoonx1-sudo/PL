"""Operation history and live console event persistence models."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class MessageLog(Base):
    __tablename__ = "message_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("ig_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    account_username: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    task_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    thread_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    group_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    operation_type: Mapped[str] = mapped_column(String(16), nullable=False)  # message | rename
    content_preview: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)  # success | failed
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_code: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False, index=True)

    account = relationship("IGAccount", back_populates="history")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "account_id": self.account_id,
            "account_username": self.account_username,
            "task_id": self.task_id,
            "thread_id": self.thread_id,
            "group_name": self.group_name,
            "operation_type": self.operation_type,
            "content_preview": self.content_preview,
            "status": self.status,
            "http_status": self.http_status,
            "error_code": self.error_code,
            "error_message": self.error_message,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class ConsoleEvent(Base):
    __tablename__ = "console_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False, index=True)
    level: Mapped[str] = mapped_column(String(16), default="info", nullable=False)  # info|success|warning|error
    category: Mapped[str] = mapped_column(String(32), default="system", nullable=False)
    account_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    account_username: Mapped[str] = mapped_column(String(64), default="system", nullable=False)
    task_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
            "level": self.level,
            "category": self.category,
            "account_id": self.account_id,
            "account_username": self.account_username,
            "task_id": self.task_id,
            "http_status": self.http_status,
            "message": self.message,
        }
