"""Registry and evaluation matrix for all Instagram integration options."""

from __future__ import annotations

from typing import Any

from integrations.base import BaseInstagramAdapter
from integrations.instagrapi_adapter import InstagrapiAdapter
from integrations.meta_graph import MetaGraphAdapter


class IntegrationRegistry:
    """Provides adapter instances and an honest capability/evaluation matrix."""

    def __init__(self, graph_base_url: str = "https://graph.instagram.com", graph_version: str = "v21.0", timeout: int = 20):
        self._adapters: dict[str, BaseInstagramAdapter] = {
            "meta_graph": MetaGraphAdapter(
                base_url=graph_base_url,
                api_version=graph_version,
                timeout=timeout,
            ),
            "instagrapi": InstagrapiAdapter(),
        }

    def get(self, integration_type: str) -> BaseInstagramAdapter:
        adapter = self._adapters.get((integration_type or "").lower())
        if adapter is None:
            raise ValueError(f"Unknown integration type: {integration_type}")
        return adapter

    def list_status(self) -> list[dict[str, Any]]:
        """Return runtime status of active adapters plus evaluation of other methods."""
        items = [adapter.capabilities() for adapter in self._adapters.values()]
        items.extend(
            [
                {
                    "id": "websocket",
                    "name": "Instagram WebSocket / MQTT",
                    "category": "Evaluated (Not Bundled)",
                    "available": False,
                    "availability_note": "Not interchangeable with Graph API; requires undocumented private protocols.",
                    "connection_methods": [],
                    "supports_session_id": False,
                    "supports_credentials": False,
                    "supports_validate_session": False,
                    "supports_fetch_groups": False,
                    "supports_group_details": False,
                    "supports_send_message": False,
                    "supports_rename_group": False,
                    "notes": (
                        "Official Instagram Messaging delivers inbound updates via Meta Webhooks rather than "
                        "public WebSocket endpoints. Live dashboard logs inside SCAR IG PANEL use SSE."
                    ),
                },
                {
                    "id": "graphql",
                    "name": "Instagram GraphQL (Private Web)",
                    "category": "Evaluated (Not Bundled)",
                    "available": False,
                    "availability_note": "Undocumented web GraphQL endpoints are excluded for compliance & stability.",
                    "connection_methods": [],
                    "supports_session_id": False,
                    "supports_credentials": False,
                    "supports_validate_session": False,
                    "supports_fetch_groups": False,
                    "supports_group_details": False,
                    "supports_send_message": False,
                    "supports_rename_group": False,
                    "notes": (
                        "Private web GraphQL endpoints are not interchangeable with the official Graph API "
                        "and change frequently, causing brittle failures and security flags."
                    ),
                },
                {
                    "id": "mobile_api",
                    "name": "Instagram Private Mobile API",
                    "category": "Evaluated (Not Bundled)",
                    "available": False,
                    "availability_note": "Direct undocumented mobile API emulation is excluded.",
                    "connection_methods": [],
                    "supports_session_id": False,
                    "supports_credentials": False,
                    "supports_validate_session": False,
                    "supports_fetch_groups": False,
                    "supports_group_details": False,
                    "supports_send_message": False,
                    "supports_rename_group": False,
                    "notes": (
                        "Direct reverse-engineered mobile API calls are unsupported. "
                        "Use the official Graph API for compliant integrations."
                    ),
                },
                {
                    "id": "playwright",
                    "name": "Playwright Browser Automation",
                    "category": "Evaluated (Not Bundled)",
                    "available": False,
                    "availability_note": "Omitted to keep Render deployments lightweight and avoid heavy Chromium installs.",
                    "connection_methods": [],
                    "supports_session_id": False,
                    "supports_credentials": False,
                    "supports_validate_session": False,
                    "supports_fetch_groups": False,
                    "supports_group_details": False,
                    "supports_send_message": False,
                    "supports_rename_group": False,
                    "notes": (
                        "Headless browsers require significant RAM/disk on Render free/starter tiers and "
                        "can trigger anti-bot checks. Excluded for stable lightweight operation."
                    ),
                },
            ]
        )
        return items
