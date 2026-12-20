"""Dashboard statistics and integration status API routes."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify

from security.auth import api_login_required

dashboard_api_bp = Blueprint("dashboard_api", __name__, url_prefix="/api")


@dashboard_api_bp.route("/dashboard/stats", methods=["GET"])
@api_login_required
def dashboard_stats():
    stats = current_app.extensions["dashboard_service"].get_stats()
    return jsonify({"ok": True, "stats": stats})


@dashboard_api_bp.route("/integrations/status", methods=["GET"])
@api_login_required
def integrations_status():
    items = current_app.extensions["integration_registry"].list_status()
    return jsonify({"ok": True, "integrations": items})
