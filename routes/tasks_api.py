"""Task management and operation history API routes."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request

from security.auth import api_login_required
from security.validators import ValidationError

tasks_api_bp = Blueprint("tasks_api", __name__, url_prefix="/api")


def _task_mgr():
    return current_app.extensions["task_manager"]


def _dashboard_svc():
    return current_app.extensions["dashboard_service"]


@tasks_api_bp.route("/tasks", methods=["GET"])
@api_login_required
def list_tasks():
    account_id_raw = request.args.get("account_id")
    account_id = int(account_id_raw) if account_id_raw and account_id_raw.isdigit() else None
    limit_raw = request.args.get("limit", "100")
    limit = int(limit_raw) if limit_raw.isdigit() else 100
    return jsonify({"ok": True, "tasks": _task_mgr().list_tasks(account_id=account_id, limit=limit)})


@tasks_api_bp.route("/tasks/start", methods=["POST"])
@api_login_required
def start_task():
    data = request.get_json(silent=True) or {}
    raw_acc_id = data.get("account_id")
    if raw_acc_id is None or not str(raw_acc_id).isdigit():
        return jsonify({"ok": False, "error": "Select a valid Instagram account."}), 400
    account_id = int(raw_acc_id)
    task_type = str(data.get("task_type") or "")
    overrides = data.get("overrides") if isinstance(data.get("overrides"), dict) else {}
    # Allow passing common top-level override fields smoothly
    for key in ("thread_ids", "message_text", "custom_group_name", "delay_sec", "repeat_count"):
        if key in data and key not in overrides:
            overrides[key] = data[key]
    try:
        task = _task_mgr().start_task(account_id, task_type, overrides=overrides)
        return jsonify({"ok": True, "task": task}), 201
    except ValidationError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@tasks_api_bp.route("/tasks/<string:task_id>", methods=["GET"])
@api_login_required
def get_task(task_id: str):
    task = _task_mgr().get_task(task_id)
    if task is None:
        return jsonify({"ok": False, "error": "Task not found."}), 404
    return jsonify({"ok": True, "task": task})


@tasks_api_bp.route("/tasks/<string:task_id>/stop", methods=["POST"])
@api_login_required
def stop_task(task_id: str):
    try:
        task = _task_mgr().stop_task(task_id)
        return jsonify({"ok": True, "task": task})
    except ValidationError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404


@tasks_api_bp.route("/tasks/stop-all", methods=["POST"])
@api_login_required
def stop_all_tasks():
    count = _task_mgr().stop_all_tasks()
    return jsonify({"ok": True, "stopped_count": count})


@tasks_api_bp.route("/history", methods=["GET"])
@api_login_required
def get_history():
    account_id_raw = request.args.get("account_id")
    account_id = int(account_id_raw) if account_id_raw and account_id_raw.isdigit() else None
    op_type = request.args.get("operation_type")
    status = request.args.get("status")
    limit_raw = request.args.get("limit", "100")
    limit = int(limit_raw) if limit_raw.isdigit() else 100
    rows = _dashboard_svc().get_history(
        account_id=account_id,
        operation_type=op_type,
        status=status,
        limit=limit,
    )
    return jsonify({"ok": True, "history": rows})
