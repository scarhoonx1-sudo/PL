"""Official Instagram Graph API / Messaging API integration adapter."""

from __future__ import annotations

from typing import Any

import requests

from integrations.base import BaseInstagramAdapter, ErrorCategory, IntegrationResult
from security.redaction import redact_text


class MetaGraphAdapter(BaseInstagramAdapter):
    """Uses official Meta/Instagram Graph API endpoints with OAuth access tokens.

    Supported on Instagram Professional (Business/Creator) accounts with approved
    messaging permissions (`instagram_basic`, `instagram_manage_messages`).
    Group thread renaming is NOT exposed by the official Graph API and explicitly
    returns `ErrorCategory.NOT_SUPPORTED`.
    """

    name = "meta_graph"
    display_name = "Instagram Graph API (Official)"

    def __init__(self, base_url: str = "https://graph.instagram.com", api_version: str = "v21.0", timeout: int = 20):
        self.base_url = base_url.rstrip("/")
        self.api_version = api_version.strip("/")
        self.timeout = timeout

    @classmethod
    def is_available(cls) -> tuple[bool, str]:
        return True, "Ready (uses official HTTPS Graph API via requests)."

    @classmethod
    def capabilities(cls) -> dict[str, Any]:
        return {
            "id": cls.name,
            "name": cls.display_name,
            "category": "Official API",
            "available": True,
            "availability_note": "Built-in via requests",
            "connection_methods": ["graph_api"],
            "supports_session_id": False,
            "supports_credentials": False,
            "supports_validate_session": True,
            "supports_fetch_groups": True,
            "supports_group_details": True,
            "supports_send_message": True,
            "supports_rename_group": False,
            "notes": (
                "Recommended compliant integration for Business/Creator accounts. "
                "Requires an OAuth access token with instagram_manage_messages permission. "
                "Thread/group renaming is not supported by Meta's official Graph API."
            ),
        }

    def _url(self, path: str) -> str:
        clean_path = path.lstrip("/")
        return f"{self.base_url}/{self.api_version}/{clean_path}"

    def _extract_token(self, credentials: dict[str, Any], connection_method: str) -> IntegrationResult | str:
        if connection_method != "graph_api":
            return IntegrationResult(
                ok=False,
                error_category=ErrorCategory.CONFIG_ERROR,
                error_message=(
                    f"Instagram Graph API requires connection method 'graph_api' with an OAuth access token, "
                    f"not '{connection_method}'."
                ),
                should_stop_task=True,
                reconnect_instructions=(
                    "Switch this account to the 'Graph API Access Token' method, or switch integration to "
                    "an adapter supporting that connection method."
                ),
            )
        token = str(credentials.get("access_token") or "").strip()
        if not token:
            return IntegrationResult(
                ok=False,
                error_category=ErrorCategory.AUTH_EXPIRED,
                error_message="Missing Graph API access token for this account.",
                should_stop_task=True,
                reconnect_instructions="Open the account settings and reconnect with a valid Instagram Graph API access token.",
            )
        return token

    def _request(
        self,
        method: str,
        path: str,
        token: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> IntegrationResult:
        headers = {"Authorization": f"Bearer {token}"}
        try:
            response = requests.request(
                method,
                self._url(path),
                headers=headers,
                params=params,
                json=json_body,
                timeout=self.timeout,
            )
        except requests.Timeout:
            return IntegrationResult(
                ok=False,
                error_category=ErrorCategory.NETWORK_ERROR,
                error_message="Graph API request timed out.",
                retryable=True,
            )
        except requests.RequestException as exc:
            return IntegrationResult(
                ok=False,
                error_category=ErrorCategory.NETWORK_ERROR,
                error_message=f"Network error contacting Graph API: {redact_text(str(exc), [token])}",
                retryable=True,
            )

        status = response.status_code
        try:
            body = response.json()
        except ValueError:
            body = {}

        if 200 <= status < 300:
            return IntegrationResult(ok=True, data=body, http_status=status)

        return self._map_error(status, body, token)

    def _map_error(self, status: int, body: Any, token: str) -> IntegrationResult:
        err = body.get("error", {}) if isinstance(body, dict) else {}
        code = err.get("code")
        subcode = err.get("error_subcode")
        raw_msg = err.get("message") or f"Graph API returned HTTP {status}."
        message = redact_text(raw_msg, [token])

        if status == 401 or code in {190, 102}:
            return IntegrationResult(
                ok=False,
                error_category=ErrorCategory.AUTH_EXPIRED,
                error_message=f"Graph API token expired or invalid: {message}",
                http_status=status,
                retryable=False,
                should_stop_task=True,
                reconnect_instructions=(
                    "Generate a fresh Instagram Graph API access token (long-lived token recommended) "
                    "and reconnect this account."
                ),
                metadata={"api_code": code, "api_subcode": subcode},
            )
        if status == 403 or code in {10, 200, 294}:
            return IntegrationResult(
                ok=False,
                error_category=ErrorCategory.PERMISSION_DENIED,
                error_message=f"Graph API permission denied: {message}",
                http_status=status,
                retryable=False,
                should_stop_task=True,
                reconnect_instructions=(
                    "Ensure the Meta app has approved 'instagram_basic' and 'instagram_manage_messages' "
                    "permissions for this Professional account."
                ),
                metadata={"api_code": code, "api_subcode": subcode},
            )
        if status == 429 or code in {4, 17, 32, 613}:
            return IntegrationResult(
                ok=False,
                error_category=ErrorCategory.RATE_LIMITED,
                error_message=f"Instagram Graph API rate limit reached: {message}",
                http_status=status,
                retryable=False,
                should_stop_task=True,
                reconnect_instructions="Pause tasks and wait for the Meta API rate limit window to reset.",
                metadata={"api_code": code, "api_subcode": subcode},
            )
        if status == 400 and code == 100:
            return IntegrationResult(
                ok=False,
                error_category=ErrorCategory.INVALID_INPUT,
                error_message=f"Graph API rejected parameters: {message}",
                http_status=status,
                retryable=False,
                should_stop_task=False,
                metadata={"api_code": code, "api_subcode": subcode},
            )
        return IntegrationResult(
            ok=False,
            error_category=ErrorCategory.API_ERROR,
            error_message=f"Graph API error ({status}): {message}",
            http_status=status,
            retryable=status >= 500,
            should_stop_task=status < 500,
            metadata={"api_code": code, "api_subcode": subcode},
        )

    def validate_session(self, credentials: dict[str, Any], connection_method: str) -> IntegrationResult:
        token_or_err = self._extract_token(credentials, connection_method)
        if isinstance(token_or_err, IntegrationResult):
            return token_or_err
        res = self._request(
            "GET",
            "/me",
            token_or_err,
            params={"fields": "id,username,name,account_type"},
        )
        if not res.ok:
            return res
        data = res.data if isinstance(res.data, dict) else {}
        profile = {
            "ig_user_id": str(data.get("id") or ""),
            "username": str(data.get("username") or ""),
            "display_name": str(data.get("name") or data.get("username") or ""),
            "account_type": str(data.get("account_type") or ""),
        }
        return IntegrationResult(ok=True, data=profile, http_status=res.http_status)

    def fetch_groups(self, credentials: dict[str, Any], connection_method: str) -> IntegrationResult:
        token_or_err = self._extract_token(credentials, connection_method)
        if isinstance(token_or_err, IntegrationResult):
            return token_or_err

        ig_user_id = str(credentials.get("ig_user_id") or "me").strip() or "me"
        res = self._request(
            "GET",
            f"/{ig_user_id}/conversations",
            token_or_err,
            params={
                "platform": "instagram",
                "fields": "id,name,participants{id,username,name},updated_time",
                "limit": 50,
            },
        )
        if not res.ok:
            return res

        raw_body = res.data
        if not isinstance(raw_body, dict):
            return IntegrationResult(
                ok=False,
                error_category=ErrorCategory.API_ERROR,
                error_message="Unexpected non-object response from Graph API conversations endpoint.",
                http_status=res.http_status,
            )

        raw_items = raw_body.get("data")
        if raw_items is None:
            raw_items = []
        if not isinstance(raw_items, list):
            return IntegrationResult(
                ok=False,
                error_category=ErrorCategory.API_ERROR,
                error_message="Graph API conversations response returned an invalid 'data' structure.",
                http_status=res.http_status,
            )

        normalized: list[dict[str, Any]] = []
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            thread_id = str(item.get("id") or "").strip()
            if not thread_id:
                continue
            participants_block = item.get("participants")
            participants: list[dict[str, Any]] = []
            if isinstance(participants_block, dict) and isinstance(participants_block.get("data"), list):
                participants = [p for p in participants_block["data"] if isinstance(p, dict)]
            elif isinstance(participants_block, list):
                participants = [p for p in participants_block if isinstance(p, dict)]

            member_names = [
                str(p.get("username") or p.get("name") or "").strip()
                for p in participants
                if str(p.get("username") or p.get("name") or "").strip()
            ]
            name = str(item.get("name") or "").strip()
            if not name:
                name = ", ".join(member_names[:3]) if member_names else f"Conversation {thread_id[-6:]}"

            normalized.append(
                {
                    "thread_id": thread_id,
                    "name": name,
                    "member_count": len(participants) if participants else None,
                    "is_admin": None,
                    "is_group": len(participants) > 2 if participants else True,
                    "metadata": {
                        "updated_time": item.get("updated_time"),
                        "participants_preview": member_names[:5],
                        "source_api": self.name,
                    },
                }
            )
        return IntegrationResult(ok=True, data=normalized, http_status=res.http_status)

    def fetch_group_details(
        self, credentials: dict[str, Any], connection_method: str, thread_id: str
    ) -> IntegrationResult:
        token_or_err = self._extract_token(credentials, connection_method)
        if isinstance(token_or_err, IntegrationResult):
            return token_or_err
        res = self._request(
            "GET",
            f"/{thread_id}",
            token_or_err,
            params={"fields": "id,name,participants{id,username,name},updated_time"},
        )
        if not res.ok:
            return res
        item = res.data if isinstance(res.data, dict) else {}
        participants_block = item.get("participants")
        participants = []
        if isinstance(participants_block, dict) and isinstance(participants_block.get("data"), list):
            participants = [p for p in participants_block["data"] if isinstance(p, dict)]
        names = [str(p.get("username") or p.get("name") or "").strip() for p in participants if p]
        names = [n for n in names if n]
        return IntegrationResult(
            ok=True,
            http_status=res.http_status,
            data={
                "thread_id": str(item.get("id") or thread_id),
                "name": str(item.get("name") or (", ".join(names[:3]) if names else f"Conversation {thread_id[-6:]}")),
                "member_count": len(participants) if participants else None,
                "is_admin": None,
                "is_group": len(participants) > 2 if participants else True,
                "metadata": {
                    "updated_time": item.get("updated_time"),
                    "participants_preview": names[:10],
                    "source_api": self.name,
                },
            },
        )

    def send_message(
        self, credentials: dict[str, Any], connection_method: str, thread_id: str, text: str
    ) -> IntegrationResult:
        token_or_err = self._extract_token(credentials, connection_method)
        if isinstance(token_or_err, IntegrationResult):
            return token_or_err
        payload = {
            "recipient": {"id": thread_id},
            "message": {"text": text},
        }
        res = self._request("POST", "/me/messages", token_or_err, json_body=payload)
        if not res.ok:
            return res
        return IntegrationResult(
            ok=True,
            data=res.data if isinstance(res.data, dict) else {},
            http_status=res.http_status,
        )

    def rename_group(
        self, credentials: dict[str, Any], connection_method: str, thread_id: str, new_title: str
    ) -> IntegrationResult:
        return IntegrationResult(
            ok=False,
            error_category=ErrorCategory.NOT_SUPPORTED,
            error_message=(
                "Group renaming is not supported by Meta's official Instagram Graph API. "
                "No request was sent."
            ),
            retryable=False,
            should_stop_task=True,
            reconnect_instructions=(
                "Official Graph API only supports messaging and conversation listing on approved "
                "Professional accounts. Group rename requires a supported integration that exposes thread title updates."
            ),
        )
