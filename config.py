"""Application configuration driven by environment variables."""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

from cryptography.fernet import Fernet
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
INSTANCE_DIR = BASE_DIR / "instance"

load_dotenv(BASE_DIR / ".env")


def _normalize_database_url(raw_url: str | None) -> str:
    """Normalize Render/Heroku postgres URLs and fall back to SQLite locally."""
    if not raw_url or not raw_url.strip():
        INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
        db_path = INSTANCE_DIR / "scar_ig_panel.db"
        return f"sqlite:///{db_path.as_posix()}"

    url = raw_url.strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://") :]
    return url


def _load_or_create_dev_keys() -> tuple[str, str]:
    """Persist generated keys locally in development so restarts keep DB data readable."""
    INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
    key_file = INSTANCE_DIR / ".dev_keys.json"
    if key_file.exists():
        try:
            data = json.loads(key_file.read_text(encoding="utf-8"))
            if data.get("secret_key") and data.get("encryption_key"):
                return data["secret_key"], data["encryption_key"]
        except (OSError, json.JSONDecodeError):
            pass

    secret_key = secrets.token_urlsafe(48)
    encryption_key = Fernet.generate_key().decode("ascii")
    try:
        key_file.write_text(
            json.dumps(
                {"secret_key": secret_key, "encryption_key": encryption_key},
                indent=2,
            ),
            encoding="utf-8",
        )
        try:
            os.chmod(key_file, 0o600)
        except OSError:
            pass
    except OSError:
        pass
    return secret_key, encryption_key


def _env_bool(name: str, default: bool = False) -> bool:
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int, minimum: int | None = None, maximum: int | None = None) -> int:
    try:
        value = int(os.environ.get(name, str(default)).strip())
    except ValueError:
        value = default
    if minimum is not None:
        value = max(minimum, value)
    if maximum is not None:
        value = min(maximum, value)
    return value


class Config:
    APP_NAME = "SCAR IG PANEL"
    APP_VERSION = "1.0.0"

    IS_RENDER = bool(os.environ.get("RENDER"))
    ENV = os.environ.get("FLASK_ENV", "production" if IS_RENDER else "development").lower()
    DEBUG = _env_bool("FLASK_DEBUG", default=False)
    TESTING = False

    _dev_secret, _dev_enc = (
        ("", "")
        if (os.environ.get("SECRET_KEY") and os.environ.get("ENCRYPTION_KEY"))
        else _load_or_create_dev_keys()
    )

    SECRET_KEY = os.environ.get("SECRET_KEY") or _dev_secret
    ENCRYPTION_KEY = os.environ.get("ENCRYPTION_KEY") or _dev_enc

    SECRET_KEY_FROM_ENV = bool(os.environ.get("SECRET_KEY"))
    ENCRYPTION_KEY_FROM_ENV = bool(os.environ.get("ENCRYPTION_KEY"))

    DATABASE_URL = _normalize_database_url(os.environ.get("DATABASE_URL"))
    IS_SQLITE = DATABASE_URL.startswith("sqlite:")

    PORT = _env_int("PORT", 5000, minimum=1, maximum=65535)
    HOST = os.environ.get("HOST", "0.0.0.0")

    # Session & cookie security
    SESSION_COOKIE_NAME = "scar_ig_session"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = os.environ.get("SESSION_COOKIE_SAMESITE", "Lax")
    SESSION_COOKIE_SECURE = _env_bool(
        "SESSION_COOKIE_SECURE",
        default=IS_RENDER or ENV == "production",
    )
    SESSION_TIMEOUT_MINUTES = _env_int("SESSION_TIMEOUT_MINUTES", 720, minimum=5, maximum=10080)

    # Panel admin bootstrap (optional; if unset, user completes first-run /setup UI)
    ADMIN_USERNAME = (os.environ.get("ADMIN_USERNAME") or "").strip()
    ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD") or ""

    # Default integration evaluation preference
    DEFAULT_INTEGRATION = (os.environ.get("DEFAULT_INTEGRATION") or "meta_graph").strip().lower()
    GRAPH_API_VERSION = (os.environ.get("GRAPH_API_VERSION") or "v21.0").strip()
    GRAPH_API_BASE_URL = (os.environ.get("GRAPH_API_BASE_URL") or "https://graph.instagram.com").rstrip("/")
    HTTP_TIMEOUT_SECONDS = _env_int("HTTP_TIMEOUT_SECONDS", 20, minimum=5, maximum=60)

    # Safety floors / rate limits
    MIN_MESSAGE_DELAY_SEC = _env_int("MIN_MESSAGE_DELAY_SEC", 2, minimum=1, maximum=300)
    MIN_RENAME_DELAY_SEC = _env_int("MIN_RENAME_DELAY_SEC", 5, minimum=1, maximum=600)
    MAX_REQUESTS_PER_MINUTE_CAP = _env_int("MAX_REQUESTS_PER_MINUTE_CAP", 60, minimum=1, maximum=120)

    # Live console ring buffer size
    CONSOLE_BUFFER_SIZE = _env_int("CONSOLE_BUFFER_SIZE", 500, minimum=50, maximum=5000)

    @classmethod
    def security_warnings(cls) -> list[str]:
        warnings: list[str] = []
        if not cls.SECRET_KEY_FROM_ENV:
            warnings.append("SECRET_KEY is not set via environment variable (using local generated key).")
        if not cls.ENCRYPTION_KEY_FROM_ENV:
            warnings.append("ENCRYPTION_KEY is not set via environment variable (using local generated key).")
        if cls.IS_RENDER and cls.IS_SQLITE:
            warnings.append(
                "Using ephemeral SQLite database on Render. Configure DATABASE_URL with PostgreSQL for persistence."
            )
        return warnings


class TestConfig(Config):
    TESTING = True
    DEBUG = False
    SESSION_COOKIE_SECURE = False
    IS_RENDER = False
    ENV = "testing"
    SECRET_KEY = "test-secret-key-for-pytest-only-not-for-production"
    ENCRYPTION_KEY = Fernet.generate_key().decode("ascii")
    SECRET_KEY_FROM_ENV = True
    ENCRYPTION_KEY_FROM_ENV = True
    DATABASE_URL = "sqlite:///:memory:"
    IS_SQLITE = True
    MIN_MESSAGE_DELAY_SEC = 0
    MIN_RENAME_DELAY_SEC = 0
