"""Base contract and structured result types for Instagram integrations."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ErrorCategory(str, Enum):
    NONE = "none"
    AUTH_EXPIRED = "auth_expired"
    PERMISSION_DENIED = "permission_denied"
    CHALLENGE_REQUIRED = "challenge_required"
    RATE_LIMITED = "rate_limited"
    NOT_SUPPORTED = "not_supported"
    INVALID_INPUT = "invalid_input"
    NETWORK_ERROR = "network_error"
    API_ERROR = "api_error"
    DEPENDENCY_MISSING = "dependency_missing"
    CONFIG_ERROR = "config_error"


# Errors where repeating the request could trigger lockouts or violate limits.
FATAL_TASK_ERRORS = frozenset(
    {
        ErrorCategory.AUTH_EXPIRED,
        ErrorCategory.PERMISSION_DENIED,
        ErrorCategory.CHALLENGE_REQUIRED,
        ErrorCategory.NOT_SUPPORTED,
        ErrorCategory.DEPENDENCY_MISSING,
        ErrorCategory.CONFIG_ERROR,
    }
)


@dataclass
class IntegrationResult:
    ok: bool
    data: Any = None
    error_message: str = ""
    error_category: ErrorCategory = ErrorCategory.NONE
    http_status: int | None = None
    retryable: bool = False
    should_stop_task: bool = False
    reconnect_instructions: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_error_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "error": self.error_message,
            "error_category": self.error_category.value,
            "http_status": self.http_status,
            "retryable": self.retryable,
            "should_stop_task": self.should_stop_task,
            "reconnect_instructions": self.reconnect_instructions,
        }


class BaseInstagramAdapter(ABC):
    """Abstract interface implemented by every Instagram integration module."""

    name: str = "base"
    display_name: str = "Base Adapter"

    @classmethod
    @abstractmethod
    def is_available(cls) -> tuple[bool, str]:
        """Return whether required libraries/dependencies are installed."""

    @classmethod
    @abstractmethod
    def capabilities(cls) -> dict[str, Any]:
        """Declare exact supported operations and limitations."""

    @abstractmethod
    def validate_session(self, credentials: dict[str, Any], connection_method: str) -> IntegrationResult:
        """Validate authentication state without bypassing security checks."""

    @abstractmethod
    def fetch_groups(self, credentials: dict[str, Any], connection_method: str) -> IntegrationResult:
        """Retrieve available groups/conversations in a normalized list."""

    @abstractmethod
    def fetch_group_details(
        self, credentials: dict[str, Any], connection_method: str, thread_id: str
    ) -> IntegrationResult:
        """Retrieve details for a single group/conversation ID."""

    @abstractmethod
    def send_message(
        self, credentials: dict[str, Any], connection_method: str, thread_id: str, text: str
    ) -> IntegrationResult:
        """Send a single message to the given thread/group ID."""

    @abstractmethod
    def rename_group(
        self, credentials: dict[str, Any], connection_method: str, thread_id: str, new_title: str
    ) -> IntegrationResult:
        """Rename a group thread where supported by the underlying API."""
