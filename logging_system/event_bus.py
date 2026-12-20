"""Thread-safe live event bus backed by DB persistence and SSE subscriber queues."""

from __future__ import annotations

import logging
import queue
import threading
from collections import deque
from datetime import datetime, timezone
from typing import Any

from database import session_scope
from models.history import ConsoleEvent
from security.redaction import redact_text

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class EventBus:
    """In-process pub/sub event bus for SSE live console streaming."""

    def __init__(self, max_buffer: int = 500) -> None:
        self._lock = threading.RLock()
        self._buffer: deque[dict[str, Any]] = deque(maxlen=max_buffer)
        self._subscribers: list[queue.Queue[dict[str, Any]]] = []
        self._seq = 0
        self._persist_enabled = True

    def configure(self, max_buffer: int = 500, persist: bool = True) -> None:
        with self._lock:
            self._buffer = deque(self._buffer, maxlen=max_buffer)
            self._persist_enabled = persist

    def emit(
        self,
        message: str,
        *,
        level: str = "info",
        category: str = "system",
        account_id: int | None = None,
        account_username: str = "system",
        task_id: str | None = None,
        http_status: int | None = None,
        extra_secrets: list[str] | None = None,
        persist: bool | None = None,
    ) -> dict[str, Any]:
        level_clean = level.lower() if level.lower() in {"info", "success", "warning", "error"} else "info"
        safe_message = redact_text(message, extra_secrets=extra_secrets, max_len=1000)
        safe_username = redact_text(account_username or "system", max_len=64) or "system"
        now = _utcnow()

        db_id: int | None = None
        should_persist = self._persist_enabled if persist is None else persist
        if should_persist:
            try:
                with session_scope() as db:
                    row = ConsoleEvent(
                        timestamp=now,
                        level=level_clean,
                        category=str(category)[:32],
                        account_id=account_id,
                        account_username=safe_username,
                        task_id=task_id,
                        http_status=http_status,
                        message=safe_message,
                    )
                    db.add(row)
                    db.flush()
                    db_id = row.id
            except Exception as exc:
                logger.debug("Failed to persist console event: %s", type(exc).__name__)

        with self._lock:
            self._seq += 1
            event: dict[str, Any] = {
                "id": db_id or self._seq,
                "seq": self._seq,
                "timestamp": now.isoformat(),
                "level": level_clean,
                "category": str(category)[:32],
                "account_id": account_id,
                "account_username": safe_username,
                "task_id": task_id,
                "http_status": http_status,
                "message": safe_message,
            }
            self._buffer.append(event)
            dead: list[queue.Queue[dict[str, Any]]] = []
            for sub in self._subscribers:
                try:
                    sub.put_nowait(event)
                except queue.Full:
                    try:
                        sub.get_nowait()
                        sub.put_nowait(event)
                    except queue.Empty:
                        dead.append(sub)
            for sub in dead:
                if sub in self._subscribers:
                    self._subscribers.remove(sub)
        return event

    def subscribe(self) -> queue.Queue[dict[str, Any]]:
        q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=250)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def recent(self, limit: int = 200, level: str | None = None, account_id: int | None = None) -> list[dict[str, Any]]:
        # Read from DB if available so logs survive reloads/restarts
        try:
            with session_scope() as db:
                query = db.query(ConsoleEvent)
                if level and level in {"info", "success", "warning", "error"}:
                    query = query.filter(ConsoleEvent.level == level)
                if account_id is not None:
                    query = query.filter(ConsoleEvent.account_id == account_id)
                rows = query.order_by(ConsoleEvent.id.desc()).limit(max(1, min(limit, 1000))).all()
                rows.reverse()
                return [row.to_dict() for row in rows]
        except Exception:
            with self._lock:
                items = list(self._buffer)
            if level and level in {"info", "success", "warning", "error"}:
                items = [e for e in items if e.get("level") == level]
            if account_id is not None:
                items = [e for e in items if e.get("account_id") == account_id]
            return items[-limit:]

    def clear(self) -> int:
        deleted = 0
        try:
            with session_scope() as db:
                deleted = db.query(ConsoleEvent).delete()
        except Exception as exc:
            logger.debug("Failed to clear persisted console events: %s", type(exc).__name__)
        with self._lock:
            if deleted == 0:
                deleted = len(self._buffer)
            self._buffer.clear()
            for sub in self._subscribers:
                try:
                    sub.put_nowait({"type": "clear", "timestamp": _utcnow().isoformat()})
                except queue.Full:
                    pass
        return deleted


event_bus = EventBus()
