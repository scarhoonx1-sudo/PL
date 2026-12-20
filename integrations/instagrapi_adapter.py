"""Optional modular instagrapi integration adapter.

Gracefully detects whether `instagrapi` is installed in the runtime.
Never attempts to bypass Instagram security checks, challenges, or rate limits.
Halts tasks cleanly on authentication, permission, challenge, or feedback errors.
"""

from __future__ import annotations

import importlib.util
from typing import Any

from integrations.base import BaseInstagramAdapter, ErrorCategory, IntegrationResult
from security.redaction import redact_text


def _instagrapi_installed() -> bool:
    return importlib.util.find_spec("instagrapi") is not None


class InstagrapiAdapter(BaseInstagramAdapter):
    name = "instagrapi"
    display_name = "Instagrapi SDK (Optional)"

    @classmethod
    def is_available(cls) -> tuple[bool, str]:
        if _instagrapi_installed():
            return True, "instagrapi library detected in runtime."
        return (
            False,
            "Optional package 'instagrapi' is not installed in this environment. "
            "Install it manually only if your use case complies with Instagram's terms.",
        )

    @classmethod
    def capabilities(cls) -> dict[str, Any]:
        avail, note = cls.is_available()
        return {
            "id": cls.name,
            "name": cls.display_name,
            "category": "Optional Community SDK",
            "available": avail,
            "availability_note": note,
            "connection_methods": ["session_id", "credentials"],
            "supports_session_id": True,
            "supports_credentials": True,
            "supports_validate_session": avail,
            "supports_fetch_groups": avail,
            "supports_group_details": avail,
            "supports_send_message": avail,
            "supports_rename_group": avail,
            "notes": (
                "Optional unofficial SDK. Sessions may expire and accounts may trigger Instagram "
                "security challenges or rate limits. Use at your own discretion and review "
                "Instagram's Terms of Service. Challenges and auth errors immediately stop tasks."
            ),
        }

    def _build_client(self, credentials: dict[str, Any], connection_method: str) -> tuple[Any, IntegrationResult | None]:
        avail, note = self.is_available()
        if not avail:
            return None, IntegrationResult(
                ok=False,
                error_category=ErrorCategory.DEPENDENCY_MISSING,
                error_message=note,
                retryable=False,
                should_stop_task=True,
                reconnect_instructions="Use the official Instagram Graph API integration, or install 'instagrapi' in your runtime.",
            )

        from instagrapi import Client  # type: ignore

        client = Client()
        client.delay_range = [1, 2]
        secrets_to_redact = [
            str(credentials.get("session_id") or ""),
            str(credentials.get("password") or ""),
        ]

        try:
            if connection_method == "session_id":
                session_id = str(credentials.get("session_id") or "").strip()
                if not session_id:
                    return None, IntegrationResult(
                        ok=False,
                        error_category=ErrorCategory.AUTH_EXPIRED,
                        error_message="Missing Instagram session ID.",
                        should_stop_task=True,
                        reconnect_instructions="Provide a valid session ID on the account reconnect screen.",
                    )
                client.login_by_sessionid(session_id)
                return client, None

            if connection_method == "credentials":
                username = str(credentials.get("username") or "").strip()
                password = str(credentials.get("password") or "")
                if not username or not password:
                    return None, IntegrationResult(
                        ok=False,
                        error_category=ErrorCategory.AUTH_EXPIRED,
                        error_message="Missing Instagram username or password.",
                        should_stop_task=True,
                        reconnect_instructions="Reconnect this account with valid credentials.",
                    )
                client.login(username, password)
                return client, None

            return None, IntegrationResult(
                ok=False,
                error_category=ErrorCategory.CONFIG_ERROR,
                error_message=f"Connection method '{connection_method}' is not supported by instagrapi adapter.",
                should_stop_task=True,
            )
        except Exception as exc:
            return None, self._classify_exception(exc, secrets_to_redact)

    def _classify_exception(self, exc: Exception, secrets_to_redact: list[str] | None = None) -> IntegrationResult:
        exc_name = type(exc).__name__
        msg = redact_text(str(exc), extra_secrets=secrets_to_redact)

        if exc_name in {"LoginRequired", "BadPassword", "BadCredentials", "InvalidUser", "ReloginAttemptExceeded"}:
            return IntegrationResult(
                ok=False,
                error_category=ErrorCategory.AUTH_EXPIRED,
                error_message=f"Authentication failed ({exc_name}): {msg}",
                retryable=False,
                should_stop_task=True,
                reconnect_instructions="Session expired or credentials were rejected. Reconnect with a fresh session.",
            )
        if exc_name in {"ChallengeRequired", "TwoFactorRequired", "CheckpointRequired", "ChallengeUnknownStep"}:
            return IntegrationResult(
                ok=False,
                error_category=ErrorCategory.CHALLENGE_REQUIRED,
                error_message=f"Instagram requires account verification ({exc_name}). Task halted.",
                retryable=False,
                should_stop_task=True,
                reconnect_instructions=(
                    "Complete the security verification directly in the official Instagram app/browser, "
                    "then update your session in SCAR IG PANEL. Do not retry repeatedly."
                ),
            )
        if exc_name in {"FeedbackRequired", "PleaseWaitFewMinutes", "RateLimitError", "ClientThrottledError"}:
            return IntegrationResult(
                ok=False,
                error_category=ErrorCategory.RATE_LIMITED,
                error_message=f"Instagram rate limit / restriction ({exc_name}): {msg}",
                retryable=False,
                should_stop_task=True,
                reconnect_instructions="Stop automated tasks and allow the account to cool down before trying again.",
            )
        if exc_name in {"ClientForbiddenError", "PrivateError", "UserNotFound"}:
            return IntegrationResult(
                ok=False,
                error_category=ErrorCategory.PERMISSION_DENIED,
                error_message=f"Permission denied ({exc_name}): {msg}",
                retryable=False,
                should_stop_task=True,
                reconnect_instructions="Verify this account has access/admin permission for the target group.",
            )
        if "Connection" in exc_name or "Timeout" in exc_name:
            return IntegrationResult(
                ok=False,
                error_category=ErrorCategory.NETWORK_ERROR,
                error_message=f"Network error ({exc_name}): {msg}",
                retryable=True,
            )
        return IntegrationResult(
            ok=False,
            error_category=ErrorCategory.API_ERROR,
            error_message=f"Instagrapi error ({exc_name}): {msg}",
            retryable=False,
            should_stop_task=True,
        )

    def _secrets(self, credentials: dict[str, Any]) -> list[str]:
        return [
            str(credentials.get("session_id") or ""),
            str(credentials.get("password") or ""),
        ]

    def validate_session(self, credentials: dict[str, Any], connection_method: str) -> IntegrationResult:
        client, err = self._build_client(credentials, connection_method)
        if err:
            return err
        try:
            info = client.account_info()
            return IntegrationResult(
                ok=True,
                data={
                    "ig_user_id": str(getattr(info, "pk", "") or ""),
                    "username": str(getattr(info, "username", "") or ""),
                    "display_name": str(getattr(info, "full_name", "") or getattr(info, "username", "") or ""),
                    "account_type": "private" if getattr(info, "is_private", False) else "public",
                },
            )
        except Exception as exc:
            return self._classify_exception(exc, self._secrets(credentials))

    def fetch_groups(self, credentials: dict[str, Any], connection_method: str) -> IntegrationResult:
        client, err = self._build_client(credentials, connection_method)
        if err:
            return err
        try:
            raw_threads = client.direct_threads(amount=50)
            if raw_threads is None:
                raw_threads = []
            if not isinstance(raw_threads, (list, tuple)):
                return IntegrationResult(
                    ok=False,
                    error_category=ErrorCategory.API_ERROR,
                    error_message="Unexpected non-list response from direct_threads().",
                )
            normalized: list[dict[str, Any]] = []
            for thread in raw_threads:
                if thread is None:
                    continue
                if isinstance(thread, dict):
                    tid = str(thread.get("id") or thread.get("thread_id") or "").strip()
                    title = str(thread.get("thread_title") or thread.get("name") or "").strip()
                    users = thread.get("users") if isinstance(thread.get("users"), list) else []
                    is_group = bool(thread.get("is_group", len(users) > 1))
                else:
                    tid = str(getattr(thread, "id", "") or "").strip()
                    title = str(getattr(thread, "thread_title", "") or "").strip()
                    users = getattr(thread, "users", None) or []
                    is_group = bool(getattr(thread, "is_group", len(users) > 1 if isinstance(users, list) else True))
                if not tid:
                    continue
                usernames = []
                if isinstance(users, list):
                    for u in users:
                        uname = u.get("username") if isinstance(u, dict) else getattr(u, "username", None)
                        if uname:
                            usernames.append(str(uname))
                if not title:
                    title = ", ".join(usernames[:3]) if usernames else f"Thread {tid[-6:]}"
                normalized.append(
                    {
                        "thread_id": tid,
                        "name": title,
                        "member_count": len(users) if isinstance(users, list) else None,
                        "is_admin": None,
                        "is_group": is_group,
                        "metadata": {
                            "participants_preview": usernames[:5],
                            "source_api": self.name,
                        },
                    }
                )
            return IntegrationResult(ok=True, data=normalized)
        except Exception as exc:
            return self._classify_exception(exc, self._secrets(credentials))

    def fetch_group_details(
        self, credentials: dict[str, Any], connection_method: str, thread_id: str
    ) -> IntegrationResult:
        client, err = self._build_client(credentials, connection_method)
        if err:
            return err
        try:
            thread = client.direct_thread(thread_id)
            title = str(getattr(thread, "thread_title", "") or "").strip()
            users = getattr(thread, "users", None) or []
            usernames = [str(getattr(u, "username", "")) for u in users if getattr(u, "username", None)]
            return IntegrationResult(
                ok=True,
                data={
                    "thread_id": str(getattr(thread, "id", thread_id)),
                    "name": title or (", ".join(usernames[:3]) if usernames else f"Thread {thread_id[-6:]}"),
                    "member_count": len(users) if isinstance(users, list) else None,
                    "is_admin": None,
                    "is_group": bool(getattr(thread, "is_group", True)),
                    "metadata": {
                        "participants_preview": usernames[:10],
                        "source_api": self.name,
                    },
                },
            )
        except Exception as exc:
            return self._classify_exception(exc, self._secrets(credentials))

    def send_message(
        self, credentials: dict[str, Any], connection_method: str, thread_id: str, text: str
    ) -> IntegrationResult:
        client, err = self._build_client(credentials, connection_method)
        if err:
            return err
        try:
            res = client.direct_send(text, thread_ids=[int(thread_id)] if thread_id.isdigit() else [thread_id])
            return IntegrationResult(ok=True, data={"message_id": str(getattr(res, "id", "") or "")})
        except Exception as exc:
            return self._classify_exception(exc, self._secrets(credentials))

    def rename_group(
        self, credentials: dict[str, Any], connection_method: str, thread_id: str, new_title: str
    ) -> IntegrationResult:
        client, err = self._build_client(credentials, connection_method)
        if err:
            return err
        try:
            if not hasattr(client, "direct_thread_rename"):
                return IntegrationResult(
                    ok=False,
                    error_category=ErrorCategory.NOT_SUPPORTED,
                    error_message="Installed instagrapi version does not expose direct_thread_rename().",
                    should_stop_task=True,
                )
            ok = client.direct_thread_rename(thread_id, new_title)
            if not ok:
                return IntegrationResult(
                    ok=False,
                    error_category=ErrorCategory.API_ERROR,
                    error_message="Instagram did not confirm the group rename operation.",
                    should_stop_task=True,
                )
            return IntegrationResult(ok=True, data={"thread_id": thread_id, "new_title": new_title})
        except Exception as exc:
            return self._classify_exception(exc, self._secrets(credentials))
