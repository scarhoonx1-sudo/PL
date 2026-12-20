"""SCAR IG PANEL — Flask application factory and production WSGI entrypoint."""

from __future__ import annotations

import atexit
import logging
import os
import signal
import sys
from datetime import datetime, timedelta, timezone

from flask import Flask, jsonify

from account_manager.service import AccountService
from config import Config
from database import check_db_health, create_tables, dispose_db, get_session, init_engine, remove_session
from group_manager.service import GroupService
from integrations.registry import IntegrationRegistry
from logging_system.event_bus import event_bus
from models.user import PanelUser
from routes.accounts_api import accounts_api_bp
from routes.auth_api import auth_api_bp
from routes.console_api import console_api_bp
from routes.dashboard_api import dashboard_api_bp
from routes.groups_api import groups_api_bp
from routes.pages import pages_bp
from routes.tasks_api import tasks_api_bp
from security.crypto import CredentialCipher
from security.csrf import enforce_csrf
from security.redaction import redact_text
from services.dashboard import DashboardService
from task_manager.manager import TaskManager


def _configure_logging(app: Flask) -> None:
    level = logging.DEBUG if app.config.get("DEBUG") else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=sys.stdout,
    )
    # Reduce noisy access logs from Werkzeug/urllib3 if needed
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def _bootstrap_admin_from_env(app: Flask) -> None:
    username = (app.config.get("ADMIN_USERNAME") or "").strip()
    password = app.config.get("ADMIN_PASSWORD") or ""
    if not username or not password:
        return
    try:
        db = get_session()
        if db.query(PanelUser.id).first() is None:
            user = PanelUser(
                username=username,
                role="admin",
                is_active=True,
                created_at=datetime.now(timezone.utc),
            )
            user.set_password(password)
            db.add(user)
            db.commit()
            event_bus.emit(
                f"Bootstrapped panel admin account '{username}' from environment.",
                level="info",
                category="security",
                account_username=username,
            )
    except Exception as exc:
        app.logger.warning("Admin bootstrap skipped: %s", redact_text(str(exc)))
    finally:
        remove_session()


def create_app(config_object: type[Config] = Config) -> Flask:
    app = Flask(__name__, static_folder="static", template_folder="templates")
    app.config.from_object(config_object)
    app.permanent_session_lifetime = timedelta(minutes=int(app.config.get("SESSION_TIMEOUT_MINUTES", 720)))

    _configure_logging(app)

    # Database initialization
    init_engine(app.config["DATABASE_URL"])
    create_tables()

    # Live console ring buffer
    event_bus.configure(
        max_buffer=int(app.config.get("CONSOLE_BUFFER_SIZE", 500)),
        persist=not app.config.get("TESTING", False) or True,
    )

    # Core services
    cipher = CredentialCipher(app.config["ENCRYPTION_KEY"])
    registry = IntegrationRegistry(
        graph_base_url=app.config.get("GRAPH_API_BASE_URL", "https://graph.instagram.com"),
        graph_version=app.config.get("GRAPH_API_VERSION", "v21.0"),
        timeout=int(app.config.get("HTTP_TIMEOUT_SECONDS", 20)),
    )
    account_service = AccountService(
        cipher=cipher,
        registry=registry,
        min_message_delay=float(app.config.get("MIN_MESSAGE_DELAY_SEC", 2)),
        min_rename_delay=float(app.config.get("MIN_RENAME_DELAY_SEC", 5)),
        max_rpm_cap=int(app.config.get("MAX_REQUESTS_PER_MINUTE_CAP", 60)),
    )
    group_service = GroupService(account_service=account_service, registry=registry)
    task_manager = TaskManager(
        account_service=account_service,
        registry=registry,
        min_message_delay=float(app.config.get("MIN_MESSAGE_DELAY_SEC", 2)),
        min_rename_delay=float(app.config.get("MIN_RENAME_DELAY_SEC", 5)),
        max_rpm_cap=int(app.config.get("MAX_REQUESTS_PER_MINUTE_CAP", 60)),
    )
    dashboard_service = DashboardService(registry=registry)

    app.extensions["cipher"] = cipher
    app.extensions["integration_registry"] = registry
    app.extensions["account_service"] = account_service
    app.extensions["group_service"] = group_service
    app.extensions["task_manager"] = task_manager
    app.extensions["dashboard_service"] = dashboard_service

    # Recover any orphaned active tasks from prior server restart
    task_manager.recover_orphaned_tasks()

    # Optional env-var admin creation
    _bootstrap_admin_from_env(app)

    # Surface security configuration warnings clearly
    if not app.config.get("TESTING"):
        for warn in config_object.security_warnings():
            app.logger.warning(warn)
            event_bus.emit(warn, level="warning", category="security", account_username="system")
        event_bus.emit(
            f"{app.config['APP_NAME']} v{app.config['APP_VERSION']} started ({'SQLite' if app.config['IS_SQLITE'] else 'PostgreSQL'}).",
            level="success",
            category="system",
            account_username="system",
        )

    # Hooks
    app.before_request(enforce_csrf)

    @app.after_request
    def _security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; "
            "img-src 'self' data:; "
            "connect-src 'self'; "
            "frame-ancestors 'none';",
        )
        return response

    @app.teardown_appcontext
    def _cleanup_session(_exc=None):
        remove_session()

    # Health endpoints (for Render health checks & uptime monitoring)
    @app.route("/health", methods=["GET"])
    def health():
        db_ok, db_msg = check_db_health()
        status_code = 200 if db_ok else 503
        return (
            jsonify(
                {
                    "status": "ok" if db_ok else "degraded",
                    "app": app.config["APP_NAME"],
                    "version": app.config["APP_VERSION"],
                    "database": db_msg,
                    "db_backend": "sqlite" if app.config["IS_SQLITE"] else "postgresql",
                    "warnings": config_object.security_warnings() if not app.config.get("TESTING") else [],
                }
            ),
            status_code,
        )

    @app.route("/api/health", methods=["GET"])
    def api_health():
        return health()

    # Register blueprints
    app.register_blueprint(pages_bp)
    app.register_blueprint(auth_api_bp)
    app.register_blueprint(accounts_api_bp)
    app.register_blueprint(groups_api_bp)
    app.register_blueprint(tasks_api_bp)
    app.register_blueprint(console_api_bp)
    app.register_blueprint(dashboard_api_bp)

    # Error handlers (never leak raw tracebacks or secrets)
    @app.errorhandler(404)
    def _not_found(_err):
        return jsonify({"ok": False, "error": "Resource not found."}), 404

    @app.errorhandler(405)
    def _method_not_allowed(_err):
        return jsonify({"ok": False, "error": "Method not allowed."}), 405

    @app.errorhandler(500)
    def _internal_error(err):
        app.logger.error("Unhandled server error: %s", redact_text(str(err)))
        event_bus.emit("Internal backend error encountered (check server logs).", level="error", category="system")
        return jsonify({"ok": False, "error": "An internal server error occurred."}), 500

    # Graceful shutdown registration
    if not app.config.get("TESTING"):

        def _graceful_shutdown(*_args):
            app.logger.info("Graceful shutdown initiated for %s...", app.config["APP_NAME"])
            task_manager.shutdown(timeout=5.0)
            dispose_db()

        atexit.register(_graceful_shutdown)
        for sig_name in ("SIGTERM", "SIGINT"):
            sig = getattr(signal, sig_name, None)
            if sig is not None:
                try:
                    prev_handler = signal.getsignal(sig)

                    def _handler(signum, frame, _prev=prev_handler):
                        _graceful_shutdown()
                        if callable(_prev) and _prev not in (signal.SIG_DFL, signal.SIG_IGN):
                            _prev(signum, frame)
                        elif _prev == signal.SIG_DFL:
                            signal.signal(signum, signal.SIG_DFL)
                            os.kill(os.getpid(), signum)

                    signal.signal(sig, _handler)
                except (ValueError, OSError):
                    pass

    return app


app = create_app()


if __name__ == "__main__":
    app.run(host=Config.HOST, port=Config.PORT, debug=Config.DEBUG, threaded=True)
