"""Multi-account management and per-account settings API routes."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request

from security.auth import api_login_required
from security.validators import ValidationError

accounts_api_bp = Blueprint("accounts_api", __name__, url_prefix="/api/accounts")


def _account_svc():
    return current_app.extensions["account_service"]


def _task_mgr():
    return current_app.extensions["task_manager"]


@accounts_api_bp.route("", methods=["GET"])
@api_login_required
def list_accounts():
    return jsonify({"ok": True, "accounts": _account_svc().list_accounts()})


@accounts_api_bp.route("", methods=["POST"])
@api_login_required
def create_account():
    data = request.get_json(silent=True) or {}
    verify_now = bool(data.get("verify_now", False))
    try:
        account = _account_svc().create_account(data, verify_now=verify_now)
        return jsonify({"ok": True, "account": account}), 201
    except ValidationError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@accounts_api_bp.route("/<int:account_id>", methods=["GET"])
@api_login_required
def get_account(account_id: int):
    account = _account_svc().get_account(account_id)
    if account is None:
        return jsonify({"ok": False, "error": "Account not found."}), 404
    return jsonify({"ok": True, "account": account})


@accounts_api_bp.route("/<int:account_id>", methods=["DELETE"])
@api_login_required
def delete_account(account_id: int):
    try:
        _task_mgr().stop_account_tasks(account_id)
        username = _account_svc().delete_account(account_id)
        return jsonify({"ok": True, "removed_username": username})
    except ValidationError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404


@accounts_api_bp.route("/<int:account_id>/settings", methods=["GET"])
@api_login_required
def get_settings(account_id: int):
    account = _account_svc().get_account(account_id)
    if account is None:
        return jsonify({"ok": False, "error": "Account not found."}), 404
    return jsonify({"ok": True, "settings": account.get("settings", {})})


@accounts_api_bp.route("/<int:account_id>/settings", methods=["PUT", "PATCH"])
@api_login_required
def update_settings(account_id: int):
    data = request.get_json(silent=True) or {}
    try:
        settings = _account_svc().update_settings(account_id, data)
        return jsonify({"ok": True, "settings": settings})
    except ValidationError as exc:
        status = 404 if "not found" in str(exc).lower() else 400
        return jsonify({"ok": False, "error": str(exc)}), status


@accounts_api_bp.route("/<int:account_id>/verify", methods=["POST"])
@api_login_required
def verify_account(account_id: int):
    try:
        result = _account_svc().verify_session(account_id)
        return jsonify(result), (200 if result.get("ok") else 400)
    except ValidationError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404


@accounts_api_bp.route("/<int:account_id>/reconnect", methods=["POST"])
@api_login_required
def reconnect_account(account_id: int):
    data = request.get_json(silent=True) or {}
    verify_now = bool(data.get("verify_now", True))
    try:
        _task_mgr().stop_account_tasks(account_id)
        result = _account_svc().reconnect_account(account_id, data, verify_now=verify_now)
        return jsonify(result), (200 if result.get("ok") else 400)
    except ValidationError as exc:
        status = 404 if "not found" in str(exc).lower() else 400
        return jsonify({"ok": False, "error": str(exc)}), status


@accounts_api_bp.route("/<int:account_id>/disconnect", methods=["POST"])
@api_login_required
def disconnect_account(account_id: int):
    try:
        _task_mgr().stop_account_tasks(account_id)
        account = _account_svc().disconnect_account(account_id)
        return jsonify({"ok": True, "account": account})
    except ValidationError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404
