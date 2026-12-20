"""Account lifecycle, encrypted credentials, session validation, and isolated settings."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from database import session_scope
from integrations.base import ErrorCategory
from integrations.registry import IntegrationRegistry
from logging_system.event_bus import event_bus
from models.account import AccountSettings, IGAccount
from models.group import IGGroup
from models.task import Task
from security.crypto import CredentialCipher, CryptoError, mask_secret
from security.redaction import redact_text
from security.validators import (
    ValidationError,
    validate_connection_method,
    validate_float_range,
    validate_group_name,
    validate_hhmm,
    validate_ig_username,
    validate_int_range,
    validate_integration_type,
    validate_message_text,
    validate_thread_id,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _default_integration_for_method(method: str) -> str:
    if method == "graph_api":
        return "meta_graph"
    return "instagrapi"


def serialize_account(account: IGAccount, *, include_settings: bool = True, counts: dict[str, int] | None = None) -> dict[str, Any]:
    """Return a strictly sanitized account representation without secrets."""
    try:
        profile = json.loads(account.profile_json or "{}")
        if not isinstance(profile, dict):
            profile = {}
    except json.JSONDecodeError:
        profile = {}

    data: dict[str, Any] = {
        "id": account.id,
        "username": account.username,
        "display_name": account.display_name or account.username,
        "connection_method": account.connection_method,
        "integration_type": account.integration_type,
        "credential_hint": account.credential_hint,
        "connection_status": account.connection_status,
        "session_status": account.session_status,
        "last_error": account.last_error,
        "reconnect_instructions": account.reconnect_instructions,
        "profile": {
            "ig_user_id": profile.get("ig_user_id", ""),
            "account_type": profile.get("account_type", ""),
        },
        "last_checked_at": account.last_checked_at.isoformat() if account.last_checked_at else None,
        "created_at": account.created_at.isoformat() if account.created_at else None,
        "updated_at": account.updated_at.isoformat() if account.updated_at else None,
    }
    if include_settings and account.settings is not None:
        data["settings"] = account.settings.to_dict()
    if counts is not None:
        data["counts"] = counts
    return data


class AccountService:
    def __init__(
        self,
        cipher: CredentialCipher,
        registry: IntegrationRegistry,
        *,
        min_message_delay: float = 2.0,
        min_rename_delay: float = 5.0,
        max_rpm_cap: int = 60,
    ) -> None:
        self.cipher = cipher
        self.registry = registry
        self.min_message_delay = float(min_message_delay)
        self.min_rename_delay = float(min_rename_delay)
        self.max_rpm_cap = int(max_rpm_cap)

    def _build_credential_payload(
        self,
        connection_method: str,
        username: str,
        data: dict[str, Any],
    ) -> tuple[dict[str, Any], str]:
        if connection_method == "session_id":
            session_id = str(data.get("session_id") or "").strip()
            if not session_id or len(session_id) < 10:
                raise ValidationError("A valid Instagram session ID (minimum 10 characters) is required.")
            return {"session_id": session_id, "username": username}, mask_secret(session_id)

        if connection_method == "credentials":
            password = str(data.get("password") or "")
            if not password or len(password) < 4:
                raise ValidationError("Account password is required for username/password login.")
            return {"username": username, "password": password}, f"pwd:{mask_secret(username, 3)}"

        # graph_api
        access_token = str(data.get("access_token") or "").strip()
        if not access_token or len(access_token) < 12:
            raise ValidationError("A valid Instagram Graph API access token is required.")
        ig_user_id = str(data.get("ig_user_id") or "").strip()
        if ig_user_id and not ig_user_id.isdigit():
            raise ValidationError("Instagram User ID must be numeric if provided.")
        payload: dict[str, Any] = {"access_token": access_token, "username": username}
        if ig_user_id:
            payload["ig_user_id"] = ig_user_id
        return payload, mask_secret(access_token)

    def list_accounts(self) -> list[dict[str, Any]]:
        with session_scope() as db:
            accounts = db.query(IGAccount).order_by(IGAccount.created_at.desc()).all()
            result: list[dict[str, Any]] = []
            for acc in accounts:
                group_count = db.query(IGGroup.id).filter(IGGroup.account_id == acc.id).count()
                active_tasks = (
                    db.query(Task.id)
                    .filter(
                        Task.account_id == acc.id,
                        Task.status.in_(["queued", "running", "paused_cooldown", "waiting_schedule", "stopping"]),
                    )
                    .count()
                )
                result.append(
                    serialize_account(
                        acc,
                        include_settings=True,
                        counts={"groups": group_count, "active_tasks": active_tasks},
                    )
                )
            return result

    def get_account(self, account_id: int) -> dict[str, Any] | None:
        with session_scope() as db:
            acc = db.get(IGAccount, account_id)
            if acc is None:
                return None
            group_count = db.query(IGGroup.id).filter(IGGroup.account_id == acc.id).count()
            active_tasks = (
                db.query(Task.id)
                .filter(
                    Task.account_id == acc.id,
                    Task.status.in_(["queued", "running", "paused_cooldown", "waiting_schedule", "stopping"]),
                )
                .count()
            )
            return serialize_account(
                acc,
                include_settings=True,
                counts={"groups": group_count, "active_tasks": active_tasks},
            )

    def create_account(self, data: dict[str, Any], *, verify_now: bool = False) -> dict[str, Any]:
        username = validate_ig_username(data.get("username"))
        display_name = str(data.get("display_name") or "").strip()[:100] or username
        connection_method = validate_connection_method(data.get("connection_method") or "graph_api")
        raw_integration = data.get("integration_type")
        integration_type = (
            validate_integration_type(raw_integration)
            if raw_integration
            else _default_integration_for_method(connection_method)
        )

        # Ensure adapter compatibility
        adapter = self.registry.get(integration_type)
        caps = adapter.capabilities()
        if connection_method not in caps.get("connection_methods", []):
            raise ValidationError(
                f"{adapter.display_name} does not support '{connection_method}'. "
                f"Supported methods: {', '.join(caps.get('connection_methods', []))}."
            )

        cred_payload, hint = self._build_credential_payload(connection_method, username, data)
        encrypted = self.cipher.encrypt_dict(cred_payload)

        with session_scope() as db:
            existing = db.query(IGAccount).filter(IGAccount.username == username).first()
            if existing is not None:
                raise ValidationError(f"Account '@{username}' already exists. Use Reconnect instead.")

            account = IGAccount(
                username=username,
                display_name=display_name,
                connection_method=connection_method,
                integration_type=integration_type,
                encrypted_credentials=encrypted,
                credential_hint=hint,
                connection_status="unverified",
                session_status="pending_verification",
                last_error="",
                reconnect_instructions="",
            )
            account.settings = AccountSettings(
                message_delay_sec=max(5.0, self.min_message_delay),
                rename_delay_sec=max(10.0, self.min_rename_delay),
                cooldown_after_messages=10,
                cooldown_duration_sec=60.0,
                max_requests_per_minute=min(12, self.max_rpm_cap),
            )
            db.add(account)
            db.flush()
            account_id = account.id

        event_bus.emit(
            f"Account added using {connection_method} ({integration_type}).",
            level="success",
            category="account",
            account_id=account_id,
            account_username=username,
        )

        if verify_now:
            self.verify_session(account_id)

        result = self.get_account(account_id)
        assert result is not None
        return result

    def decrypt_account_credentials(self, account_id: int) -> tuple[dict[str, Any], str, str, str]:
        """Return (credentials_dict, connection_method, integration_type, username)."""
        with session_scope() as db:
            acc = db.get(IGAccount, account_id)
            if acc is None:
                raise ValidationError("Account not found.")
            creds = self.cipher.decrypt_dict(acc.encrypted_credentials)
            return creds, acc.connection_method, acc.integration_type, acc.username

    def verify_session(self, account_id: int) -> dict[str, Any]:
        with session_scope() as db:
            acc = db.get(IGAccount, account_id)
            if acc is None:
                raise ValidationError("Account not found.")
            username = acc.username
            method = acc.connection_method
            integration_type = acc.integration_type
            enc = acc.encrypted_credentials

        try:
            creds = self.cipher.decrypt_dict(enc)
        except CryptoError as exc:
            self._update_status(
                account_id,
                connection_status="error",
                session_status="decrypt_failed",
                last_error=str(exc),
                reconnect_instructions="Verify ENCRYPTION_KEY and reconnect this account.",
            )
            event_bus.emit(str(exc), level="error", category="auth", account_id=account_id, account_username=username)
            return {"ok": False, "error": str(exc), "error_category": ErrorCategory.CONFIG_ERROR.value, "account": self.get_account(account_id)}

        adapter = self.registry.get(integration_type)
        res = adapter.validate_session(creds, method)

        now = _utcnow()
        if res.ok:
            profile = res.data if isinstance(res.data, dict) else {}
            if profile.get("ig_user_id") and method == "graph_api" and not creds.get("ig_user_id"):
                creds["ig_user_id"] = str(profile["ig_user_id"])
                new_enc = self.cipher.encrypt_dict(creds)
            else:
                new_enc = None
            with session_scope() as db:
                acc = db.get(IGAccount, account_id)
                if acc:
                    acc.connection_status = "connected"
                    acc.session_status = "active"
                    acc.last_error = ""
                    acc.reconnect_instructions = ""
                    acc.last_checked_at = now
                    if profile.get("display_name"):
                        acc.display_name = str(profile["display_name"])[:120]
                    acc.profile_json = json.dumps(profile)
                    if new_enc:
                        acc.encrypted_credentials = new_enc
            event_bus.emit(
                f"Account connected and session verified via {adapter.display_name}.",
                level="success",
                category="account",
                account_id=account_id,
                account_username=username,
                http_status=res.http_status,
            )
            return {"ok": True, "account": self.get_account(account_id), "profile": profile}

        status_map = {
            ErrorCategory.AUTH_EXPIRED: ("expired", "expired"),
            ErrorCategory.CHALLENGE_REQUIRED: ("challenge_required", "challenge_required"),
            ErrorCategory.PERMISSION_DENIED: ("error", "permission_denied"),
            ErrorCategory.DEPENDENCY_MISSING: ("disconnected", "adapter_unavailable"),
            ErrorCategory.RATE_LIMITED: ("error", "rate_limited"),
        }
        conn_status, sess_status = status_map.get(res.error_category, ("error", "invalid"))
        self._update_status(
            account_id,
            connection_status=conn_status,
            session_status=sess_status,
            last_error=res.error_message,
            reconnect_instructions=res.reconnect_instructions,
        )
        level = "warning" if res.error_category == ErrorCategory.DEPENDENCY_MISSING else "error"
        event_bus.emit(
            res.error_message,
            level=level,
            category="auth",
            account_id=account_id,
            account_username=username,
            http_status=res.http_status,
        )
        return {
            **res.to_error_dict(),
            "account": self.get_account(account_id),
        }

    def _update_status(
        self,
        account_id: int,
        *,
        connection_status: str,
        session_status: str,
        last_error: str = "",
        reconnect_instructions: str = "",
    ) -> None:
        with session_scope() as db:
            acc = db.get(IGAccount, account_id)
            if acc:
                acc.connection_status = connection_status
                acc.session_status = session_status
                acc.last_error = redact_text(last_error)
                acc.reconnect_instructions = redact_text(reconnect_instructions)
                acc.last_checked_at = _utcnow()

    def mark_runtime_error(self, account_id: int, category: ErrorCategory, message: str, instructions: str = "") -> None:
        if category == ErrorCategory.AUTH_EXPIRED:
            self._update_status(
                account_id,
                connection_status="expired",
                session_status="expired",
                last_error=message,
                reconnect_instructions=instructions or "Session expired. Reconnect this account.",
            )
        elif category == ErrorCategory.CHALLENGE_REQUIRED:
            self._update_status(
                account_id,
                connection_status="challenge_required",
                session_status="challenge_required",
                last_error=message,
                reconnect_instructions=instructions
                or "Complete verification inside Instagram, then reconnect this account.",
            )
        elif category == ErrorCategory.RATE_LIMITED:
            self._update_status(
                account_id,
                connection_status="error",
                session_status="rate_limited",
                last_error=message,
                reconnect_instructions=instructions or "Pause tasks and let rate limits reset.",
            )

    def reconnect_account(self, account_id: int, data: dict[str, Any], *, verify_now: bool = True) -> dict[str, Any]:
        with session_scope() as db:
            acc = db.get(IGAccount, account_id)
            if acc is None:
                raise ValidationError("Account not found.")
            username = acc.username
            method = validate_connection_method(data.get("connection_method") or acc.connection_method)
            raw_integration = data.get("integration_type")
            integration_type = (
                validate_integration_type(raw_integration)
                if raw_integration
                else _default_integration_for_method(method)
            )
            adapter = self.registry.get(integration_type)
            if method not in adapter.capabilities().get("connection_methods", []):
                raise ValidationError(f"{adapter.display_name} does not support '{method}'.")
            cred_payload, hint = self._build_credential_payload(method, username, data)
            acc.connection_method = method
            acc.integration_type = integration_type
            acc.encrypted_credentials = self.cipher.encrypt_dict(cred_payload)
            acc.credential_hint = hint
            acc.connection_status = "unverified"
            acc.session_status = "pending_verification"
            acc.last_error = ""
            acc.reconnect_instructions = ""
            if data.get("display_name"):
                acc.display_name = str(data["display_name"]).strip()[:100]

        event_bus.emit(
            f"Credentials updated for reconnect ({method} via {integration_type}).",
            level="info",
            category="account",
            account_id=account_id,
            account_username=username,
        )
        if verify_now:
            return self.verify_session(account_id)
        return {"ok": True, "account": self.get_account(account_id)}

    def disconnect_account(self, account_id: int) -> dict[str, Any]:
        with session_scope() as db:
            acc = db.get(IGAccount, account_id)
            if acc is None:
                raise ValidationError("Account not found.")
            username = acc.username
            acc.connection_status = "disconnected"
            acc.session_status = "disconnected"
            acc.last_error = ""
            acc.reconnect_instructions = "Click Reconnect to resume operations for this account."
        event_bus.emit(
            "Account disconnected.",
            level="warning",
            category="account",
            account_id=account_id,
            account_username=username,
        )
        return self.get_account(account_id)  # type: ignore

    def update_settings(self, account_id: int, data: dict[str, Any]) -> dict[str, Any]:
        """Update settings strictly for the specified account_id only."""
        with session_scope() as db:
            acc = db.get(IGAccount, account_id)
            if acc is None:
                raise ValidationError("Account not found.")
            settings = acc.settings
            if settings is None:
                settings = AccountSettings(account_id=account_id)
                db.add(settings)
                db.flush()

            if "display_name" in data:
                display = str(data["display_name"] or "").strip()[:100]
                if display:
                    acc.display_name = display

            if "message_text" in data:
                settings.message_text = validate_message_text(data["message_text"], required=False)
            if "message_delay_sec" in data:
                settings.message_delay_sec = validate_float_range(
                    data["message_delay_sec"], "Message delay", self.min_message_delay, 3600.0
                )
            if "messaging_mode" in data:
                mode = str(data["messaging_mode"]).strip().lower()
                if mode not in {"single", "multi"}:
                    raise ValidationError("Messaging mode must be 'single' or 'multi'.")
                settings.messaging_mode = mode
            if "single_group_thread_id" in data:
                raw_tid = str(data["single_group_thread_id"] or "").strip()
                if raw_tid:
                    valid, cleaned, note = validate_thread_id(raw_tid)
                    if not valid:
                        raise ValidationError(note)
                    settings.single_group_thread_id = cleaned
                else:
                    settings.single_group_thread_id = ""
            if "message_repeat_count" in data:
                settings.message_repeat_count = validate_int_range(
                    data["message_repeat_count"], "Message repeat count", 1, 1000
                )
            if "auto_stop_on_error" in data:
                settings.auto_stop_on_error = bool(data["auto_stop_on_error"])

            if "custom_group_name" in data:
                settings.custom_group_name = validate_group_name(data["custom_group_name"], required=False)
            if "rename_delay_sec" in data:
                settings.rename_delay_sec = validate_float_range(
                    data["rename_delay_sec"], "Rename delay", self.min_rename_delay, 3600.0
                )
            if "rename_mode" in data:
                rmode = str(data["rename_mode"]).strip().lower()
                if rmode not in {"single", "multi"}:
                    raise ValidationError("Rename mode must be 'single' or 'multi'.")
                settings.rename_mode = rmode
            if "rename_repeat_count" in data:
                settings.rename_repeat_count = validate_int_range(
                    data["rename_repeat_count"], "Rename repeat count", 1, 500
                )

            if "cooldown_after_messages" in data:
                settings.cooldown_after_messages = validate_int_range(
                    data["cooldown_after_messages"], "Cooldown after messages", 0, 500
                )
            if "cooldown_duration_sec" in data:
                settings.cooldown_duration_sec = validate_float_range(
                    data["cooldown_duration_sec"], "Cooldown duration", 0.0, 7200.0
                )
            if "max_requests_per_minute" in data:
                settings.max_requests_per_minute = validate_int_range(
                    data["max_requests_per_minute"], "Max requests per minute", 1, self.max_rpm_cap
                )
            if "schedule_enabled" in data:
                settings.schedule_enabled = bool(data["schedule_enabled"])
            if "schedule_start_time" in data:
                settings.schedule_start_time = validate_hhmm(data["schedule_start_time"], "Schedule start time")
            if "schedule_end_time" in data:
                settings.schedule_end_time = validate_hhmm(data["schedule_end_time"], "Schedule end time")

            username = acc.username
            snapshot = settings.to_dict()

        event_bus.emit(
            "Account settings saved independently.",
            level="info",
            category="settings",
            account_id=account_id,
            account_username=username,
        )
        return snapshot

    def delete_account(self, account_id: int) -> str:
        with session_scope() as db:
            acc = db.get(IGAccount, account_id)
            if acc is None:
                raise ValidationError("Account not found.")
            username = acc.username
            db.delete(acc)
        event_bus.emit(
            "Account removed and stored credentials purged.",
            level="warning",
            category="account",
            account_id=None,
            account_username=username,
        )
        return username
