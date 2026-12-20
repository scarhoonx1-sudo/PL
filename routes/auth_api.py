"""Panel authentication API routes."""

from __future__ import annotations

from datetime import datetime, timezone

from flask import Blueprint, jsonify, request

from database import get_session
from logging_system.event_bus import event_bus
from models.user import PanelUser
from security.auth import (
    clear_login_session,
    get_current_user,
    has_any_panel_user,
    start_login_session,
)
from security.csrf import get_csrf_token
from security.validators import ValidationError, validate_panel_password, validate_panel_username

auth_api_bp = Blueprint("auth_api", __name__, url_prefix="/api/auth")


@auth_api_bp.route("/status", methods=["GET"])
def auth_status():
    user = get_current_user()
    return jsonify(
        {
            "ok": True,
            "setup_required": not has_any_panel_user(),
            "authenticated": user is not None,
            "user": user.to_safe_dict() if user else None,
            "csrf_token": get_csrf_token(),
        }
    )


@auth_api_bp.route("/csrf", methods=["GET"])
def csrf_token():
    return jsonify({"ok": True, "csrf_token": get_csrf_token()})


@auth_api_bp.route("/setup", methods=["POST"])
def setup_admin():
    if has_any_panel_user():
        return jsonify({"ok": False, "error": "Initial setup has already been completed."}), 409

    data = request.get_json(silent=True) or {}
    try:
        username = validate_panel_username(data.get("username"))
        password = validate_panel_password(data.get("password"))
        confirm = str(data.get("confirm_password") or "")
        if confirm and password != confirm:
            raise ValidationError("Passwords do not match.")
    except ValidationError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400

    db = get_session()
    user = PanelUser(username=username, role="admin", is_active=True, last_login_at=datetime.now(timezone.utc))
    user.set_password(password)
    db.add(user)
    db.commit()

    start_login_session(user)
    event_bus.emit(f"Panel administrator '{username}' created.", level="success", category="security", account_username=username)
    return jsonify({"ok": True, "user": user.to_safe_dict(), "csrf_token": get_csrf_token()}), 201


@auth_api_bp.route("/login", methods=["POST"])
def login():
    if not has_any_panel_user():
        return jsonify({"ok": False, "error": "Complete initial admin setup first.", "code": "SETUP_REQUIRED"}), 400

    data = request.get_json(silent=True) or {}
    username = str(data.get("username") or "").strip()
    password = str(data.get("password") or "")
    if not username or not password:
        return jsonify({"ok": False, "error": "Username and password are required."}), 400

    db = get_session()
    user = db.query(PanelUser).filter(PanelUser.username == username).first()
    if user is None or not user.is_active or not user.check_password(password):
        event_bus.emit(
            f"Failed panel login attempt for user '{username[:32]}'.",
            level="warning",
            category="security",
            account_username="panel",
        )
        return jsonify({"ok": False, "error": "Invalid username or password."}), 401

    user.last_login_at = datetime.now(timezone.utc)
    db.commit()

    start_login_session(user)
    event_bus.emit(
        f"Administrator '{user.username}' signed in.",
        level="info",
        category="security",
        account_username=user.username,
    )
    return jsonify({"ok": True, "user": user.to_safe_dict(), "csrf_token": get_csrf_token()})


@auth_api_bp.route("/logout", methods=["POST"])
def logout():
    user = get_current_user()
    if user:
        event_bus.emit(
            f"Administrator '{user.username}' signed out.",
            level="info",
            category="security",
            account_username=user.username,
        )
    clear_login_session()
    return jsonify({"ok": True, "csrf_token": get_csrf_token()})
