"""Secret redaction for logs, console events, and error responses."""

from __future__ import annotations

import re
from typing import Any

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)(sessionid\s*[=:]\s*)[^\s;&,\"']+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(access_token\s*[=:]\s*)[^\s;&,\"']+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(csrftoken\s*[=:]\s*)[^\s;&,\"']+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(password\s*[=:]\s*)[^\s;&,\"']+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(authorization\s*[=:]\s*bearer\s+)[^\s;&,\"']+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9\-._~+/]+=*"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(cookie\s*:\s*)[^\r\n]+"), r"\1[REDACTED]"),
    # Instagram access tokens commonly start with IGA/EAA
    (re.compile(r"\b(EA[A-Za-z0-9]{20,}|IG[A-Za-z0-9]{20,})\b"), "[REDACTED_TOKEN]"),
    # Fernet tokens start with gAAAAA
    (re.compile(r"\bgAAAAA[A-Za-z0-9\-_=]{20,}\b"), "[REDACTED_CIPHER]"),
    # URL-encoded Instagram sessionid format digits%3A...
    (re.compile(r"\b\d{5,}%3A[A-Za-z0-9%_\-]{10,}\b"), "[REDACTED_SESSION]"),
    (re.compile(r"\b\d{5,}:[A-Za-z0-9_\-]{10,}:\d{1,3}(?::[A-Za-z0-9_\-]+)?\b"), "[REDACTED_SESSION]"),
]

_SENSITIVE_KEYS = frozenset(
    {
        "password",
        "passwd",
        "session_id",
        "sessionid",
        "access_token",
        "token",
        "secret",
        "cookie",
        "cookies",
        "authorization",
        "encrypted_credentials",
        "credentials",
        "csrftoken",
        "api_key",
        "totp_secret",
        "two_factor_code",
    }
)


def redact_text(value: Any, extra_secrets: list[str] | None = None, max_len: int = 800) -> str:
    """Scrub sensitive tokens, cookies, passwords, and session IDs from any string."""
    if value is None:
        return ""
    text = str(value)
    if extra_secrets:
        for secret in extra_secrets:
            if secret and len(secret) >= 4:
                text = text.replace(secret, "[REDACTED]")
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    if len(text) > max_len:
        text = text[: max_len - 3] + "..."
    return text


def redact_mapping(data: dict[str, Any]) -> dict[str, Any]:
    """Recursively redact sensitive keys from a dictionary."""
    clean: dict[str, Any] = {}
    for key, val in data.items():
        if str(key).lower() in _SENSITIVE_KEYS:
            clean[key] = "[REDACTED]"
        elif isinstance(val, dict):
            clean[key] = redact_mapping(val)
        elif isinstance(val, list):
            clean[key] = [redact_mapping(item) if isinstance(item, dict) else redact_text(item) for item in val]
        elif isinstance(val, str):
            clean[key] = redact_text(val)
        else:
            clean[key] = val
    return clean
