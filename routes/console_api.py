"""Live console API routes with Server-Sent Events (SSE) streaming."""

from __future__ import annotations

import json
import queue

from flask import Blueprint, Response, jsonify, request, stream_with_context

from database import remove_session
from logging_system.event_bus import event_bus
from security.auth import api_login_required

console_api_bp = Blueprint("console_api", __name__, url_prefix="/api/console")


@console_api_bp.route("/logs", methods=["GET"])
@api_login_required
def get_logs():
    limit_raw = request.args.get("limit", "200")
    limit = int(limit_raw) if limit_raw.isdigit() else 200
    level = request.args.get("level")
    account_id_raw = request.args.get("account_id")
    account_id = int(account_id_raw) if account_id_raw and account_id_raw.isdigit() else None
    return jsonify({"ok": True, "logs": event_bus.recent(limit=limit, level=level, account_id=account_id)})


@console_api_bp.route("/clear", methods=["POST"])
@api_login_required
def clear_logs():
    deleted = event_bus.clear()
    return jsonify({"ok": True, "deleted": deleted})


@console_api_bp.route("/stream", methods=["GET"])
@api_login_required
def stream_logs():
    # Release request-scoped DB session before entering the long-lived stream
    remove_session()

    def generate():
        sub = event_bus.subscribe()
        try:
            yield ": connected\n\n"
            while True:
                try:
                    event = sub.get(timeout=15.0)
                    yield f"data: {json.dumps(event)}\n\n"
                except queue.Empty:
                    yield ": keepalive\n\n"
        except GeneratorExit:
            pass
        finally:
            event_bus.unsubscribe(sub)

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
