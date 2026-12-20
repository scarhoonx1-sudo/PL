"""Instagram group/thread model scoped to a single account."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class IGGroup(Base):
    __tablename__ = "ig_groups"
    __table_args__ = (UniqueConstraint("account_id", "thread_id", name="uq_account_thread"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("ig_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    thread_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    source: Mapped[str] = mapped_column(String(16), default="manual", nullable=False)  # manual | fetched
    member_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_admin: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    is_group: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    metadata_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    selected_for_messaging: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    selected_for_rename: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_valid: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    validation_note: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    account = relationship("IGAccount", back_populates="groups")

    def to_dict(self) -> dict:
        try:
            meta = json.loads(self.metadata_json or "{}")
            if not isinstance(meta, dict):
                meta = {}
        except json.JSONDecodeError:
            meta = {}
        return {
            "id": self.id,
            "account_id": self.account_id,
            "thread_id": self.thread_id,
            "name": self.name or f"Group {self.thread_id[-6:]}",
            "raw_name": self.name,
            "source": self.source,
            "member_count": self.member_count,
            "is_admin": self.is_admin,
            "is_group": self.is_group,
            "metadata": meta,
            "selected_for_messaging": self.selected_for_messaging,
            "selected_for_rename": self.selected_for_rename,
            "is_valid": self.is_valid,
            "validation_note": self.validation_note,
            "last_synced_at": self.last_synced_at.isoformat() if self.last_synced_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
