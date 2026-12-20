"""Group management API routes: manual validation, GC FETCH, selection."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request

from security.auth import api_login_required
from security.validators import ValidationError, validate_thread_id

groups_api_bp = Blueprint("groups_api", __name__, url_prefix="/api/accounts/<int:account_id>/groups")


def _group_svc():
    return current_app.extensions["group_service"]


@groups_api_bp.route("", methods=["GET"])
@api_login_required
def list_groups(account_id: int):
    source = request.args.get("source")
    search = request.args.get("search")
    try:
        groups = _group_svc().list_groups(account_id, source=source, search=search)
        return jsonify({"ok": True, "groups": groups})
    except ValidationError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404


@groups_api_bp.route("/validate", methods=["POST"])
@api_login_required
def validate_group_id(account_id: int):
    _ = account_id
    data = request.get_json(silent=True) or {}
    is_valid, cleaned, note = validate_thread_id(data.get("thread_id"))
    return jsonify({"ok": True, "valid": is_valid, "thread_id": cleaned, "note": note})


@groups_api_bp.route("/manual", methods=["POST"])
@api_login_required
def add_manual_groups(account_id: int):
    data = request.get_json(silent=True) or {}
    entries = data.get("groups")
    if entries is None and data.get("thread_id"):
        entries = [{"thread_id": data.get("thread_id"), "name": data.get("name", "")}]
    try:
        result = _group_svc().add_manual_groups(account_id, entries or [])
        return jsonify({"ok": True, **result}), 201 if result["added"] else 200
    except ValidationError as exc:
        status = 404 if "not found" in str(exc).lower() else 400
        return jsonify({"ok": False, "error": str(exc)}), status


@groups_api_bp.route("/fetch", methods=["POST"])
@api_login_required
def fetch_groups(account_id: int):
    """GC FETCH endpoint."""
    try:
        result = _group_svc().fetch_groups(account_id)
        return jsonify(result), (200 if result.get("ok") else 400)
    except ValidationError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404


@groups_api_bp.route("/details", methods=["POST"])
@api_login_required
def fetch_group_details(account_id: int):
    data = request.get_json(silent=True) or {}
    thread_id = str(data.get("thread_id") or "")
    try:
        result = _group_svc().fetch_group_details(account_id, thread_id)
        return jsonify(result), (200 if result.get("ok") else 400)
    except ValidationError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404


@groups_api_bp.route("/selection", methods=["PUT", "POST"])
@api_login_required
def save_selection(account_id: int):
    data = request.get_json(silent=True) or {}
    purpose = str(data.get("purpose") or "messaging").strip().lower()
    selected_ids = data.get("selected_group_ids")
    selected_tids = data.get("selected_thread_ids")
    try:
        result = _group_svc().update_selection(
            account_id,
            purpose=purpose,
            selected_group_ids=selected_ids if isinstance(selected_ids, list) else None,
            selected_thread_ids=selected_tids if isinstance(selected_tids, list) else None,
        )
        return jsonify(result)
    except ValidationError as exc:
        status = 404 if "not found" in str(exc).lower() else 400
        return jsonify({"ok": False, "error": str(exc)}), status


@groups_api_bp.route("/<int:group_id>", methods=["DELETE"])
@api_login_required
def delete_group(account_id: int, group_id: int):
    try:
        _group_svc().delete_group(account_id, group_id)
        return jsonify({"ok": True})
    except ValidationError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404
