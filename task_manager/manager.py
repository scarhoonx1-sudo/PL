"""Thread-safe task orchestrator with duplicate prevention and graceful shutdown."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from typing import Any

from account_manager.service import AccountService
from database import session_scope
from integrations.registry import IntegrationRegistry
from logging_system.event_bus import event_bus
from messaging.engine import run_messaging_task
from models.account import IGAccount
from models.group import IGGroup
from models.task import Task
from rename_manager.engine import run_rename_task
from security.redaction import redact_text
from security.validators import (
    ValidationError,
    validate_float_range,
    validate_group_name,
    validate_int_range,
    validate_message_text,
    validate_task_type,
    validate_thread_id,
)

ACTIVE_STATUSES = frozenset({"queued", "running", "paused_cooldown", "waiting_schedule", "stopping"})


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TaskManager:
    """Coordinates isolated per-account background tasks with safe cancellation."""

    def __init__(
        self,
        account_service: AccountService,
        registry: IntegrationRegistry,
        *,
        min_message_delay: float = 2.0,
        min_rename_delay: float = 5.0,
        max_rpm_cap: int = 60,
    ) -> None:
        self.account_service = account_service
        self.registry = registry
        self.min_message_delay = float(min_message_delay)
        self.min_rename_delay = float(min_rename_delay)
        self.max_rpm_cap = int(max_rpm_cap)
        self._lock = threading.RLock()
        self._stop_events: dict[str, threading.Event] = {}
        self._threads: dict[str, threading.Thread] = {}

    def recover_orphaned_tasks(self) -> int:
        """Mark tasks left active from a previous crashed/restarted process as stopped."""
        now = _utcnow()
        count = 0
        with session_scope() as db:
            orphaned = db.query(Task).filter(Task.status.in_(list(ACTIVE_STATUSES))).all()
            for task in orphaned:
                task.status = "stopped"
                task.status_note = "Stopped after server restart"
                task.stopped_at = now
                count += 1
        if count:
            event_bus.emit(
                f"Recovered {count} orphaned active task(s) from previous session and marked them stopped.",
                level="warning",
                category="task",
            )
        return count

    def _category_for_type(self, task_type: str) -> str:
        return "message" if task_type.startswith("message_") else "rename"

    def _resolve_targets(
        self,
        db,
        account: IGAccount,
        task_type: str,
        explicit_thread_ids: list[str] | None,
    ) -> list[dict[str, str]]:
        is_single = task_type.endswith("_single")
        purpose = "messaging" if task_type.startswith("message_") else "rename"

        if explicit_thread_ids:
            cleaned_targets: list[dict[str, str]] = []
            seen: set[str] = set()
            for raw in explicit_thread_ids:
                valid, tid, note = validate_thread_id(raw)
                if not valid:
                    raise ValidationError(f"Invalid group ID '{raw}': {note}")
                if tid in seen:
                    continue
                seen.add(tid)
                grp = (
                    db.query(IGGroup)
                    .filter(IGGroup.account_id == account.id, IGGroup.thread_id == tid)
                    .first()
                )
                cleaned_targets.append({"thread_id": tid, "name": grp.name if grp and grp.name else tid})
            if is_single and len(cleaned_targets) > 1:
                raise ValidationError("Single-group task accepts only one group ID.")
            return cleaned_targets

        if is_single:
            tid = (account.settings.single_group_thread_id or "").strip() if account.settings else ""
            if tid:
                valid, cleaned, note = validate_thread_id(tid)
                if not valid:
                    raise ValidationError(note)
                grp = (
                    db.query(IGGroup)
                    .filter(IGGroup.account_id == account.id, IGGroup.thread_id == cleaned)
                    .first()
                )
                return [{"thread_id": cleaned, "name": grp.name if grp and grp.name else cleaned}]
            # Fallback to first selected group if present
            query = db.query(IGGroup).filter(IGGroup.account_id == account.id)
            if purpose == "messaging":
                query = query.filter(IGGroup.selected_for_messaging.is_(True))
            else:
                query = query.filter(IGGroup.selected_for_rename.is_(True))
            grp = query.order_by(IGGroup.created_at.desc()).first()
            if grp is None:
                raise ValidationError("No target group ID configured. Enter a group ID or select a saved group.")
            return [{"thread_id": grp.thread_id, "name": grp.name or grp.thread_id}]

        # Multi-group
        query = db.query(IGGroup).filter(IGGroup.account_id == account.id)
        if purpose == "messaging":
            query = query.filter(IGGroup.selected_for_messaging.is_(True))
        else:
            query = query.filter(IGGroup.selected_for_rename.is_(True))
        rows = query.order_by(IGGroup.created_at.asc()).all()
        if not rows:
            raise ValidationError(f"No groups selected for {purpose}. Select and save groups first.")
        return [{"thread_id": r.thread_id, "name": r.name or r.thread_id} for r in rows]

    def start_task(
        self,
        account_id: int,
        task_type: str,
        overrides: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        task_type = validate_task_type(task_type)
        overrides = overrides or {}
        category = self._category_for_type(task_type)

        with self._lock:
            with session_scope() as db:
                account = db.get(IGAccount, account_id)
                if account is None:
                    raise ValidationError("Account not found.")
                if account.settings is None:
                    raise ValidationError("Account settings missing.")

                # Prevent duplicate active execution of same category on the same account
                active_same = (
                    db.query(Task)
                    .filter(
                        Task.account_id == account_id,
                        Task.status.in_(list(ACTIVE_STATUSES)),
                    )
                    .all()
                )
                for existing in active_same:
                    if self._category_for_type(existing.task_type) == category:
                        raise ValidationError(
                            f"A {category} task ({existing.id}) is already active for @{account.username}. "
                            "Stop it before starting a duplicate task."
                        )

                explicit_tids = overrides.get("thread_ids")
                if isinstance(explicit_tids, str):
                    explicit_tids = [x.strip() for x in explicit_tids.split(",") if x.strip()]
                elif explicit_tids is not None and not isinstance(explicit_tids, list):
                    raise ValidationError("thread_ids must be a list of group IDs.")

                targets = self._resolve_targets(db, account, task_type, explicit_tids)
                settings = account.settings

                if category == "message":
                    message_text = validate_message_text(
                        overrides.get("message_text", settings.message_text),
                        required=True,
                    )
                    delay_sec = validate_float_range(
                        overrides.get("delay_sec", settings.message_delay_sec),
                        "Message delay",
                        self.min_message_delay,
                        3600.0,
                    )
                    repeat_count = validate_int_range(
                        overrides.get("repeat_count", settings.message_repeat_count),
                        "Repeat count",
                        1,
                        1000,
                    )
                    payload: dict[str, Any] = {
                        "message_text": message_text,
                        "preview": redact_text(message_text, max_len=100),
                        "delay_sec": delay_sec,
                        "repeat_count": repeat_count,
                        "cooldown_after_messages": settings.cooldown_after_messages,
                        "cooldown_duration_sec": settings.cooldown_duration_sec,
                        "max_requests_per_minute": settings.max_requests_per_minute,
                        "auto_stop_on_error": settings.auto_stop_on_error,
                        "schedule_enabled": settings.schedule_enabled,
                        "schedule_start_time": settings.schedule_start_time,
                        "schedule_end_time": settings.schedule_end_time,
                    }
                else:
                    custom_name = validate_group_name(
                        overrides.get("custom_group_name", settings.custom_group_name),
                        required=True,
                    )
                    delay_sec = validate_float_range(
                        overrides.get("delay_sec", settings.rename_delay_sec),
                        "Rename delay",
                        self.min_rename_delay,
                        3600.0,
                    )
                    repeat_count = validate_int_range(
                        overrides.get("repeat_count", settings.rename_repeat_count),
                        "Rename repeat count",
                        1,
                        500,
                    )
                    payload = {
                        "custom_group_name": custom_name,
                        "preview": redact_text(custom_name, max_len=80),
                        "delay_sec": delay_sec,
                        "repeat_count": repeat_count,
                        "max_requests_per_minute": settings.max_requests_per_minute,
                        "auto_stop_on_error": settings.auto_stop_on_error,
                        "schedule_enabled": settings.schedule_enabled,
                        "schedule_start_time": settings.schedule_start_time,
                        "schedule_end_time": settings.schedule_end_time,
                    }

                task = Task(
                    account_id=account.id,
                    account_username=account.username,
                    task_type=task_type,
                    status="queued",
                    target_groups_json=json.dumps(targets),
                    payload_json=json.dumps(payload),
                    total_planned=len(targets) * payload["repeat_count"],
                    status_note="Queued",
                )
                db.add(task)
                db.flush()
                task_id = task.id
                username = account.username
                task_dict = task.to_dict()

            stop_event = threading.Event()
            worker_fn = run_messaging_task if category == "message" else run_rename_task
            thread = threading.Thread(
                target=self._run_and_cleanup,
                args=(task_id, worker_fn, account_id, username, targets, payload, stop_event),
                name=f"scar-{task_id}",
                daemon=True,
            )
            self._stop_events[task_id] = stop_event
            self._threads[task_id] = thread
            thread.start()

        return task_dict

    def _run_and_cleanup(
        self,
        task_id: str,
        worker_fn,
        account_id: int,
        username: str,
        targets: list[dict[str, str]],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> None:
        try:
            worker_fn(
                task_id,
                account_id,
                username,
                targets,
                payload,
                stop_event,
                self.account_service,
                self.registry,
            )
        finally:
            with self._lock:
                self._stop_events.pop(task_id, None)
                self._threads.pop(task_id, None)

    def stop_task(self, task_id: str) -> dict[str, Any]:
        with self._lock:
            ev = self._stop_events.get(task_id)

        with session_scope() as db:
            task = db.get(Task, task_id)
            if task is None:
                raise ValidationError("Task not found.")
            if task.status in ACTIVE_STATUSES:
                if ev is not None:
                    task.status = "stopping"
                    task.status_note = "Stop signal sent"
                else:
                    task.status = "stopped"
                    task.status_note = "Stopped cleanly"
                    task.stopped_at = _utcnow()
                task.updated_at = _utcnow()
            username = task.account_username
            acc_id = task.account_id
            result = task.to_dict()

        # Signal worker AFTER persisting "stopping" so worker's "stopped" never gets overwritten
        if ev is not None:
            ev.set()

        event_bus.emit(
            f"Stop requested for task {task_id}.",
            level="warning",
            category="task",
            account_id=acc_id,
            account_username=username,
            task_id=task_id,
        )
        return result

    def stop_account_tasks(self, account_id: int) -> int:
        with session_scope() as db:
            active_ids = [
                t.id
                for t in db.query(Task.id)
                .filter(Task.account_id == account_id, Task.status.in_(list(ACTIVE_STATUSES)))
                .all()
            ]
        for tid in active_ids:
            try:
                self.stop_task(tid)
            except ValidationError:
                pass
        return len(active_ids)

    def stop_all_tasks(self) -> int:
        with session_scope() as db:
            active_ids = [
                t.id
                for t in db.query(Task.id).filter(Task.status.in_(list(ACTIVE_STATUSES))).all()
            ]
        with self._lock:
            for tid in list(self._stop_events.keys()):
                if tid not in active_ids:
                    active_ids.append(tid)
        for tid in active_ids:
            try:
                self.stop_task(tid)
            except ValidationError:
                pass
        event_bus.emit(
            f"Stop All triggered ({len(active_ids)} task(s) signalled).",
            level="warning",
            category="task",
        )
        return len(active_ids)

    def list_tasks(self, account_id: int | None = None, limit: int = 100) -> list[dict[str, Any]]:
        with session_scope() as db:
            query = db.query(Task)
            if account_id is not None:
                query = query.filter(Task.account_id == account_id)
            rows = query.order_by(Task.created_at.desc()).limit(max(1, min(limit, 500))).all()
            return [r.to_dict() for r in rows]

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with session_scope() as db:
            task = db.get(Task, task_id)
            return task.to_dict() if task else None

    def wait_for_task(self, task_id: str, timeout: float = 5.0) -> None:
        """Helper used by tests and graceful shutdown."""
        with self._lock:
            thread = self._threads.get(task_id)
        if thread is not None:
            thread.join(timeout=timeout)

    def shutdown(self, timeout: float = 5.0) -> None:
        with self._lock:
            events = list(self._stop_events.values())
            threads = list(self._threads.values())
        for ev in events:
            ev.set()
        deadline = _utcnow().timestamp() + timeout
        for t in threads:
            remaining = max(0.1, deadline - _utcnow().timestamp())
            t.join(timeout=remaining)
