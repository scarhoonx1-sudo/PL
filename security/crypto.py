"""Authenticated encryption at rest for sensitive account credentials."""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Any

from cryptography.fernet import Fernet, InvalidToken


class CryptoError(Exception):
    """Raised when credential encryption or decryption fails."""


class CredentialCipher:
    """Fernet wrapper that accepts either a valid Fernet key or any passphrase."""

    def __init__(self, raw_key: str) -> None:
        if not raw_key or not raw_key.strip():
            raise CryptoError("ENCRYPTION_KEY must not be empty.")
        key_bytes = raw_key.strip().encode("utf-8")
        try:
            self._fernet = Fernet(key_bytes)
        except Exception:
            # Derive a deterministic 32-byte urlsafe base64 key (supports Render generateValue)
            digest = hashlib.sha256(key_bytes).digest()
            derived = base64.urlsafe_b64encode(digest)
            self._fernet = Fernet(derived)

    def encrypt_dict(self, payload: dict[str, Any]) -> str:
        raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
        return self._fernet.encrypt(raw).decode("ascii")

    def decrypt_dict(self, token: str) -> dict[str, Any]:
        if not token:
            return {}
        try:
            raw = self._fernet.decrypt(token.encode("ascii"))
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise CryptoError("Decrypted credential payload is malformed.")
            return data
        except InvalidToken as exc:
            raise CryptoError(
                "Unable to decrypt stored credentials. Verify ENCRYPTION_KEY has not changed."
            ) from exc
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CryptoError("Stored credential payload is corrupted.") from exc


def mask_secret(value: str | None, keep_end: int = 4) -> str:
    """Return a non-sensitive masked display string."""
    if not value:
        return ""
    text = str(value)
    if len(text) <= keep_end:
        return "*" * len(text)
    return f"{'*' * 8}{text[-keep_end:]}"
