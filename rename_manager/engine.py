"""Single-group and multi-group rename execution engine."""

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
from messaging.engine import _compute_interval, _update_task, is_within_schedule
from models.group import IGGroup
from models.history import MessageLog
from models.task import Task
from security.crypto import CryptoError
from security.redaction import redact_text


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def run_rename_task(
    task_id: str,
    account_id: int,
    account_username: str,
    targets: list[dict[str, str]],
    payload: dict[str, Any],
    stop_event: threading.Event,
    account_service: AccountService,
    registry: IntegrationRegistry,
) -> None:
    """Worker entrypoint executing a group rename task cleanly without silent retries."""
    new_name = str(payload.get("custom_group_name") or "").strip()
    delay_sec = float(payload.get("delay_sec") or 10.0)
    repeat_count = max(1, int(payload.get("repeat_count") or 1))
    max_rpm = max(1, int(payload.get("max_requests_per_minute") or 6))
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
        status_note="Rename task running",
    )
    event_bus.emit(
        f"Rename task {task_id} started ({len(targets)} group(s), target name '{redact_text(new_name, max_len=60)}', {interval:.1f}s interval).",
        level="info",
        category="rename",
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
            f"Rename task {task_id} aborted: {err}",
            level="error",
            category="rename",
            account_id=account_id,
            account_username=account_username,
            task_id=task_id,
        )
        return

    adapter = registry.get(integration_type)
    success_count = 0
    failure_count = 0
    halted_by_error = False
    halted_reason = ""
    halted_category = ""

    try:
        for cycle in range(repeat_count):
            for idx, target in enumerate(targets):
                if stop_event.is_set():
                    break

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

                thread_id = str(target.get("thread_id") or "")
                old_name = str(target.get("name") or thread_id)
                _update_task(
                    task_id,
                    status="running",
                    status_note=f"Renaming {idx + 1}/{len(targets)} (cycle {cycle + 1}/{repeat_count})",
                )
                started_call = time.monotonic()

                res = adapter.rename_group(creds, method, thread_id, new_name)
                if res.ok:
                    success_count += 1
                    with session_scope() as db:
                        grp = (
                            db.query(IGGroup)
                            .filter(IGGroup.account_id == account_id, IGGroup.thread_id == thread_id)
                            .first()
                        )
                        if grp:
                            grp.name = new_name
                        db.add(
                            MessageLog(
                                account_id=account_id,
                                account_username=account_username,
                                task_id=task_id,
                                thread_id=thread_id,
                                group_name=new_name,
                                operation_type="rename",
                                content_preview=redact_text(f"{old_name} -> {new_name}", max_len=140),
                                status="success",
                                http_status=res.http_status,
                            )
                        )
                        task = db.get(Task, task_id)
                        if task:
                            task.success_count = success_count
                            task.updated_at = _utcnow()

                    event_bus.emit(
                        f"Renamed group {thread_id} to '{redact_text(new_name, max_len=60)}'.",
                        level="success",
                        category="rename",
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
                                group_name=old_name,
                                operation_type="rename",
                                content_preview=redact_text(new_name, max_len=140),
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
                        f"Rename failed for {thread_id}: {err_msg}",
                        level="error",
                        category="rename",
                        account_id=account_id,
                        account_username=account_username,
                        task_id=task_id,
                        http_status=res.http_status,
                    )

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

                has_more = (cycle < repeat_count - 1) or (idx < len(targets) - 1)
                if has_more:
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
            note = f"Completed ({success_count} renamed, {failure_count} failed)"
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
            f"Rename task {task_id} {final_status}: {success_count} success, {failure_count} failed.",
            level=level,
            category="rename",
            account_id=account_id,
            account_username=account_username,
            task_id=task_id,
        )
    except Exception as exc:
        err = redact_text(f"Unexpected rename engine error: {type(exc).__name__}: {exc}")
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
            category="rename",
            account_id=account_id,
            account_username=account_username,
            task_id=task_id,
        )
