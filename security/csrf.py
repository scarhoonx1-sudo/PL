"""Session-bound CSRF protection utilities."""

from __future__ import annotations

import hmac
import secrets

from flask import current_app, jsonify, request, session

CSRF_SESSION_KEY = "_csrf_token"
CSRF_HEADER_NAME = "X-CSRF-Token"
CSRF_FORM_FIELD = "csrf_token"
STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def get_csrf_token() -> str:
    token = session.get(CSRF_SESSION_KEY)
    if not token or not isinstance(token, str):
        token = secrets.token_urlsafe(32)
        session[CSRF_SESSION_KEY] = token
    return token


def validate_csrf_token() -> bool:
    expected = session.get(CSRF_SESSION_KEY)
    if not expected or not isinstance(expected, str):
        return False
    provided = request.headers.get(CSRF_HEADER_NAME) or ""
    if not provided:
        provided = request.form.get(CSRF_FORM_FIELD) or ""
    if not provided and request.is_json:
        body = request.get_json(silent=True)
        if isinstance(body, dict):
            provided = str(body.get(CSRF_FORM_FIELD) or "")
    if not provided:
        return False
    return hmac.compare_digest(expected, provided)


def enforce_csrf():
    """before_request hook enforcing CSRF validation on state-changing requests."""
    if request.method not in STATE_CHANGING_METHODS:
        return None
    if current_app.config.get("WTF_CSRF_DISABLED"):
        return None
    if request.endpoint in {"static", "health", "api_health"}:
        return None
    if not validate_csrf_token():
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "Invalid or missing CSRF token. Please refresh the page and try again.",
                    "code": "CSRF_INVALID",
                }
            ),
            403,
        )
    return None
