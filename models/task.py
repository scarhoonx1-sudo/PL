"""Task execution model for messaging and group rename jobs."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_task_id() -> str:
    return f"TSK-{uuid.uuid4().hex[:10].upper()}"


class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_new_task_id)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("ig_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    account_username: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    task_type: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # message_single | message_multi | rename_single | rename_multi
    status: Mapped[str] = mapped_column(
        String(32), default="queued", nullable=False, index=True
    )  # queued | running | paused_cooldown | waiting_schedule | stopping | stopped | completed | failed

    target_groups_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)

    success_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failure_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_planned: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_error: Mapped[str] = mapped_column(Text, default="", nullable=False)
    error_category: Mapped[str] = mapped_column(String(48), default="", nullable=False)
    status_note: Mapped[str] = mapped_column(String(255), default="", nullable=False)

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    account = relationship("IGAccount", back_populates="tasks")

    def to_dict(self) -> dict:
        try:
            targets = json.loads(self.target_groups_json or "[]")
            if not isinstance(targets, list):
                targets = []
        except json.JSONDecodeError:
            targets = []
        try:
            payload = json.loads(self.payload_json or "{}")
            if not isinstance(payload, dict):
                payload = {}
        except json.JSONDecodeError:
            payload = {}
        return {
            "id": self.id,
            "account_id": self.account_id,
            "account_username": self.account_username,
            "task_type": self.task_type,
            "status": self.status,
            "target_groups": targets,
            "target_count": len(targets),
            "payload_summary": {
                "delay_sec": payload.get("delay_sec"),
                "repeat_count": payload.get("repeat_count"),
                "cooldown_after": payload.get("cooldown_after_messages"),
                "cooldown_sec": payload.get("cooldown_duration_sec"),
                "max_rpm": payload.get("max_requests_per_minute"),
                "preview": payload.get("preview", ""),
            },
            "success_count": self.success_count,
            "failure_count": self.failure_count,
            "total_planned": self.total_planned,
            "last_error": self.last_error,
            "error_category": self.error_category,
            "status_note": self.status_note,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "stopped_at": self.stopped_at.isoformat() if self.stopped_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
