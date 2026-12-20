"""Strict input validation helpers for accounts, groups, messages, and settings."""

from __future__ import annotations

import re
from typing import Any

# Instagram usernames: 1-30 chars, letters, digits, underscores, periods
_IG_USERNAME_RE = re.compile(r"^[A-Za-z0-9._]{1,30}$")
# Panel usernames: 3-32 chars
_PANEL_USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{3,32}$")
# Thread/group IDs: numeric (Instagram Direct) or alphanumeric Graph conversation IDs (e.g. t_123456)
_THREAD_ID_RE = re.compile(r"^(?:t_)?[A-Za-z0-9_\-]{5,120}$")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

VALID_CONNECTION_METHODS = frozenset({"session_id", "credentials", "graph_api"})
VALID_INTEGRATIONS = frozenset({"meta_graph", "instagrapi"})
VALID_TASK_TYPES = frozenset({"message_single", "message_multi", "rename_single", "rename_multi"})


class ValidationError(ValueError):
    """Raised when user-supplied input fails validation."""


def validate_panel_username(username: Any) -> str:
    value = str(username or "").strip()
    if not _PANEL_USERNAME_RE.match(value):
        raise ValidationError("Username must be 3-32 characters (letters, digits, ., _, -).")
    return value


def validate_panel_password(password: Any) -> str:
    value = str(password or "")
    if len(value) < 8 or len(value) > 128:
        raise ValidationError("Password must be between 8 and 128 characters.")
    return value


def validate_ig_username(username: Any) -> str:
    value = str(username or "").strip().lstrip("@").lower()
    if not _IG_USERNAME_RE.match(value):
        raise ValidationError("Instagram username must be 1-30 characters (letters, digits, ., _).")
    if value.startswith(".") or value.endswith(".") or ".." in value:
        raise ValidationError("Instagram username cannot start/end with a dot or contain consecutive dots.")
    return value


def validate_thread_id(raw_id: Any) -> tuple[bool, str, str]:
    """Validate an Instagram group/thread ID. Returns (is_valid, cleaned_id, note)."""
    value = str(raw_id or "").strip()
    if not value:
        return False, "", "Group/Thread ID is required."
    if any(ch.isspace() for ch in value):
        return False, value, "Group/Thread ID must not contain spaces."
    if _CONTROL_CHAR_RE.search(value):
        return False, "", "Group/Thread ID contains invalid control characters."
    if not _THREAD_ID_RE.match(value):
        return (
            False,
            value,
            "Group/Thread ID must be 5-120 characters (digits, letters, '_' or '-').",
        )
    if value.isdigit() and len(value) < 8:
        return False, value, "Numeric Instagram thread ID appears too short (minimum 8 digits)."
    return True, value, "Valid group/thread ID format."


def validate_message_text(text: Any, required: bool = False) -> str:
    value = str(text if text is not None else "")
    value = _CONTROL_CHAR_RE.sub("", value).strip()
    if required and not value:
        raise ValidationError("Message text cannot be empty.")
    if len(value) > 1000:
        raise ValidationError("Message text must be 1000 characters or fewer.")
    return value


def validate_group_name(name: Any, required: bool = False) -> str:
    value = str(name if name is not None else "")
    value = _CONTROL_CHAR_RE.sub("", value).strip()
    if required and not value:
        raise ValidationError("Custom group name cannot be empty.")
    if len(value) > 80:
        raise ValidationError("Group name must be 80 characters or fewer.")
    return value


def validate_int_range(value: Any, field_name: str, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{field_name} must be a whole number.") from exc
    if parsed < minimum or parsed > maximum:
        raise ValidationError(f"{field_name} must be between {minimum} and {maximum}.")
    return parsed


def validate_float_range(value: Any, field_name: str, minimum: float, maximum: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{field_name} must be a number.") from exc
    if parsed != parsed or parsed < minimum or parsed > maximum:  # NaN check
        raise ValidationError(f"{field_name} must be between {minimum} and {maximum}.")
    return round(parsed, 2)


def validate_hhmm(value: Any, field_name: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if not re.match(r"^(?:[01]\d|2[0-3]):[0-5]\d$", text):
        raise ValidationError(f"{field_name} must be in HH:MM (24-hour) format.")
    return text


def validate_connection_method(method: Any) -> str:
    value = str(method or "").strip().lower()
    if value not in VALID_CONNECTION_METHODS:
        raise ValidationError(f"Unsupported connection method. Choose one of: {', '.join(sorted(VALID_CONNECTION_METHODS))}.")
    return value


def validate_integration_type(integration: Any) -> str:
    value = str(integration or "").strip().lower()
    if value not in VALID_INTEGRATIONS:
        raise ValidationError(f"Unsupported integration. Choose one of: {', '.join(sorted(VALID_INTEGRATIONS))}.")
    return value


def validate_task_type(task_type: Any) -> str:
    value = str(task_type or "").strip().lower()
    if value not in VALID_TASK_TYPES:
        raise ValidationError(f"Unsupported task type. Choose one of: {', '.join(sorted(VALID_TASK_TYPES))}.")
    return value
