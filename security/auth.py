"""Panel authentication decorators and session hardening."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import current_app, jsonify, redirect, request, session, url_for

from database import get_session
from models.user import PanelUser

USER_ID_KEY = "_panel_user_id"
USERNAME_KEY = "_panel_username"
LAST_ACTIVE_KEY = "_last_active_ts"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def has_any_panel_user() -> bool:
    db = get_session()
    return db.query(PanelUser.id).first() is not None


def get_current_user() -> PanelUser | None:
    user_id = session.get(USER_ID_KEY)
    if not user_id:
        return None

    # Enforce idle timeout
    last_active_raw = session.get(LAST_ACTIVE_KEY)
    timeout_minutes = int(current_app.config.get("SESSION_TIMEOUT_MINUTES", 720))
    now = _utcnow()
    if last_active_raw:
        try:
            last_active = datetime.fromisoformat(last_active_raw)
            if last_active.tzinfo is None:
                last_active = last_active.replace(tzinfo=timezone.utc)
            if now - last_active > timedelta(minutes=timeout_minutes):
                clear_login_session()
                return None
        except ValueError:
            clear_login_session()
            return None

    db = get_session()
    user = db.get(PanelUser, user_id)
    if not user or not user.is_active:
        clear_login_session()
        return None

    session[LAST_ACTIVE_KEY] = now.isoformat()
    return user


def start_login_session(user: PanelUser) -> None:
    # Mitigate session fixation by clearing old session data first
    session.clear()
    session[USER_ID_KEY] = user.id
    session[USERNAME_KEY] = user.username
    session[LAST_ACTIVE_KEY] = _utcnow().isoformat()
    session.permanent = True
    # Ensure a fresh CSRF token exists immediately after login
    from security.csrf import get_csrf_token

    get_csrf_token()


def clear_login_session() -> None:
    session.clear()


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not has_any_panel_user():
            return redirect(url_for("pages.setup_page"))
        if get_current_user() is None:
            return redirect(url_for("pages.login_page", next=request.path))
        return fn(*args, **kwargs)

    return wrapper


def api_login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not has_any_panel_user():
            return (
                jsonify({"ok": False, "error": "Initial setup required.", "code": "SETUP_REQUIRED"}),
                401,
            )
        if get_current_user() is None:
            return (
                jsonify({"ok": False, "error": "Authentication required.", "code": "AUTH_REQUIRED"}),
                401,
            )
        return fn(*args, **kwargs)

    return wrapper
