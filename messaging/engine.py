"""Single-group and multi-group messaging execution engine."""

from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from typing import Any

from account_manager.service import AccountService
from database import session_scope
from integrations.base import FATAL_TASK_ERRORS, ErrorCategory
from integrations.registry import IntegrationRegistry
from logging_system.event_bus import event_bus
from models.history import MessageLog
from models.task import Task
from security.crypto import CryptoError
from security.redaction import redact_text


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def is_within_schedule(start_hhmm: str, end_hhmm: str, now: datetime | None = None) -> bool:
    """Return True if current UTC time is inside [start_hhmm, end_hhmm]."""
    if not start_hhmm or not end_hhmm:
        return True
    current = (now or _utcnow()).strftime("%H:%M")
    if start_hhmm <= end_hhmm:
        return start_hhmm <= current <= end_hhmm
    # Overnight window (e.g., 22:00 to 06:00)
    return current >= start_hhmm or current <= end_hhmm


def _compute_interval(delay_sec: float, max_rpm: int) -> float:
    rpm_floor = 60.0 / max(1, max_rpm)
    return max(float(delay_sec), rpm_floor)


def _update_task(task_id: str, **fields: Any) -> None:
    with session_scope() as db:
        task = db.get(Task, task_id)
        if task:
            for key, value in fields.items():
                setattr(task, key, value)
            task.updated_at = _utcnow()


def run_messaging_task(
    task_id: str,
    account_id: int,
    account_username: str,
    targets: list[dict[str, str]],
    payload: dict[str, Any],
    stop_event: threading.Event,
    account_service: AccountService,
    registry: IntegrationRegistry,
) -> None:
    """Worker entrypoint executing a messaging task cleanly with zero silent retries."""
    message_text = str(payload.get("message_text") or "").strip()
    delay_sec = float(payload.get("delay_sec") or 5.0)
    repeat_count = max(1, int(payload.get("repeat_count") or 1))
    cooldown_after = max(0, int(payload.get("cooldown_after_messages") or 0))
    cooldown_sec = max(0.0, float(payload.get("cooldown_duration_sec") or 0.0))
    max_rpm = max(1, int(payload.get("max_requests_per_minute") or 12))
    auto_stop_on_error = bool(payload.get("auto_stop_on_error", True))
    schedule_enabled = bool(payload.get("schedule_enabled", False))
    schedule_start = str(payload.get("schedule_start_time") or "")
    schedule_end = str(payload.get("schedule_end_time") or "")

    interval = _compute_interval(delay_sec, max_rpm)
    total_planned = len(targets) * repeat_count

    _update_task(
        task_id,
        status="running",
        started_at=_utcnow(),
        total_planned=total_planned,
        status_note="Task running",
    )
    event_bus.emit(
        f"Messaging task {task_id} started ({len(targets)} group(s), {repeat_count} cycle(s), {interval:.1f}s min interval).",
        level="info",
        category="task",
        account_id=account_id,
        account_username=account_username,
        task_id=task_id,
    )

    try:
        creds, method, integration_type, _ = account_service.decrypt_account_credentials(account_id)
    except (CryptoError, Exception) as exc:
        err = redact_text(str(exc))
        _update_task(
            task_id,
            status="failed",
            last_error=err,
            error_category=ErrorCategory.CONFIG_ERROR.value,
            status_note="Credential decryption failed",
            stopped_at=_utcnow(),
        )
        event_bus.emit(
            f"Messaging task {task_id} aborted: {err}",
            level="error",
            category="task",
            account_id=account_id,
            account_username=account_username,
            task_id=task_id,
        )
        return

    adapter = registry.get(integration_type)
    success_count = 0
    failure_count = 0
    sent_since_cooldown = 0
    halted_reason = ""
    halted_category = ""
    halted_by_error = False

    try:
        for cycle in range(repeat_count):
            for idx, target in enumerate(targets):
                if stop_event.is_set():
                    break

                # Respect scheduling window
                while schedule_enabled and not is_within_schedule(schedule_start, schedule_end):
                    _update_task(
                        task_id,
                        status="waiting_schedule",
                        status_note=f"Waiting for schedule window {schedule_start}-{schedule_end} UTC",
                    )
                    if stop_event.wait(15.0):
                        break
                if stop_event.is_set():
                    break

                _update_task(
                    task_id,
                    status="running",
                    status_note=f"Cycle {cycle + 1}/{repeat_count} · Group {idx + 1}/{len(targets)}",
                )

                thread_id = str(target.get("thread_id") or "")
                group_name = str(target.get("name") or thread_id)
                started_call = time.monotonic()

                res = adapter.send_message(creds, method, thread_id, message_text)
                if res.ok:
                    success_count += 1
                    sent_since_cooldown += 1
                    with session_scope() as db:
                        db.add(
                            MessageLog(
                                account_id=account_id,
                                account_username=account_username,
                                task_id=task_id,
                                thread_id=thread_id,
                                group_name=group_name,
                                operation_type="message",
                                content_preview=redact_text(message_text, max_len=140),
                                status="success",
                                http_status=res.http_status,
                            )
                        )
                        task = db.get(Task, task_id)
                        if task:
                            task.success_count = success_count
                            task.updated_at = _utcnow()

                    event_bus.emit(
                        f"Message sent to {group_name} ({thread_id}).",
                        level="success",
                        category="message",
                        account_id=account_id,
                        account_username=account_username,
                        task_id=task_id,
                        http_status=res.http_status,
                    )
                else:
                    failure_count += 1
                    err_msg = redact_text(res.error_message)
                    with session_scope() as db:
                        db.add(
                            MessageLog(
                                account_id=account_id,
                                account_username=account_username,
                                task_id=task_id,
                                thread_id=thread_id,
                                group_name=group_name,
                                operation_type="message",
                                content_preview=redact_text(message_text, max_len=140),
                                status="failed",
                                http_status=res.http_status,
                                error_code=res.error_category.value,
                                error_message=err_msg,
                            )
                        )
                        task = db.get(Task, task_id)
                        if task:
                            task.failure_count = failure_count
                            task.last_error = err_msg
                            task.error_category = res.error_category.value
                            task.updated_at = _utcnow()

                    event_bus.emit(
                        f"Message failed for {group_name} ({thread_id}): {err_msg}",
                        level="error",
                        category="message",
                        account_id=account_id,
                        account_username=account_username,
                        task_id=task_id,
                        http_status=res.http_status,
                    )

                    # Never silently retry auth/permission/challenge/rate-limit/unsupported errors
                    if (
                        res.error_category in FATAL_TASK_ERRORS
                        or res.error_category == ErrorCategory.RATE_LIMITED
                        or res.should_stop_task
                        or auto_stop_on_error
                    ):
                        account_service.mark_runtime_error(
                            account_id,
                            res.error_category,
                            err_msg,
                            res.reconnect_instructions,
                        )
                        halted_by_error = True
                        halted_reason = err_msg
                        halted_category = res.error_category.value
                        break

                # Determine if more iterations remain
                has_more = (cycle < repeat_count - 1) or (idx < len(targets) - 1)
                if not has_more:
                    continue

                # Cooldown after N successful messages
                if cooldown_after > 0 and cooldown_sec > 0 and sent_since_cooldown >= cooldown_after:
                    sent_since_cooldown = 0
                    _update_task(
                        task_id,
                        status="paused_cooldown",
                        status_note=f"Cooldown pause ({cooldown_sec:.0f}s) after {cooldown_after} messages",
                    )
                    event_bus.emit(
                        f"Cooldown active for {cooldown_sec:.0f}s (task {task_id}).",
                        level="warning",
                        category="cooldown",
                        account_id=account_id,
                        account_username=account_username,
                        task_id=task_id,
                    )
                    if stop_event.wait(cooldown_sec):
                        break
                    continue

                elapsed = time.monotonic() - started_call
                wait_time = max(0.0, interval - elapsed)
                if wait_time > 0 and stop_event.wait(wait_time):
                    break

            if stop_event.is_set() or halted_by_error:
                break

        if stop_event.is_set():
            final_status = "stopped"
            note = "Stopped by user"
            level = "warning"
        elif halted_by_error:
            final_status = "failed"
            note = f"Halted on error ({halted_category})"
            level = "error"
        else:
            final_status = "completed"
            note = f"Completed ({success_count} sent, {failure_count} failed)"
            level = "success" if failure_count == 0 else "warning"

        _update_task(
            task_id,
            status=final_status,
            status_note=note,
            last_error=halted_reason or "",
            error_category=halted_category,
            stopped_at=_utcnow(),
        )
        event_bus.emit(
            f"Messaging task {task_id} {final_status}: {success_count} success, {failure_count} failed.",
            level=level,
            category="task",
            account_id=account_id,
            account_username=account_username,
            task_id=task_id,
        )
    except Exception as exc:
        err = redact_text(f"Unexpected messaging engine error: {type(exc).__name__}: {exc}")
        _update_task(
            task_id,
            status="failed",
            last_error=err,
            error_category=ErrorCategory.API_ERROR.value,
            status_note="Engine exception",
            stopped_at=_utcnow(),
        )
        event_bus.emit(
            err,
            level="error",
            category="task",
            account_id=account_id,
            account_username=account_username,
            task_id=task_id,
        )
