"""Typed errors. Every error carries the HTTP status (when there is one) and the server message."""
from __future__ import annotations

from typing import Any, Dict, Optional


class SinapsiError(Exception):
    """Base class for every error raised by the SDK."""

    def __init__(self, message: str, status: Optional[int] = None, body: Any = None) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.body = body


class AccessDeniedError(SinapsiError):
    """No token, a bad token, or a role that does not allow the action (HTTP 401 or 403)."""


class NotFoundError(SinapsiError):
    """HTTP 404. A space you have no access to also answers 404."""


class PageNotFoundError(NotFoundError):
    """The page does not exist in your view of the space or wiki."""


class RateLimitedError(SinapsiError):
    """HTTP 429. `retry_after` is the number of seconds from the Retry-After header, if sent."""

    def __init__(self, message: str, retry_after: Optional[float] = None, status: int = 429, body: Any = None) -> None:
        super().__init__(message, status, body)
        self.retry_after = retry_after


class QuotaExceededError(SinapsiError):
    """HTTP 402: the plan's quota is used up, or the item is outside the plan's viewing window."""


class InvalidRequestError(SinapsiError):
    """HTTP 400 or 422: the request was rejected as malformed."""


class ServerError(SinapsiError):
    """HTTP 5xx."""


class ConnectionFailedError(SinapsiError):
    """Network failure or timeout, no answer from the server."""


class ToolError(SinapsiError):
    """An MCP tool answered with an error message that fits no other class."""


class ConflictError(SinapsiError):
    """A write was rejected because the page changed after `base_version`. Nothing was written.

    `current_version` is the version to pass as `base_version` next time.
    `changed_sections_now_say` maps section ids to their current text (up to 300 characters each).
    """

    def __init__(
        self,
        message: str,
        current_version: Optional[str] = None,
        changed_sections_now_say: Optional[Dict[str, str]] = None,
        fix: Optional[str] = None,
        status: Optional[int] = None,
        body: Any = None,
    ) -> None:
        super().__init__(message, status, body)
        self.current_version = current_version
        self.changed_sections_now_say = changed_sections_now_say or {}
        self.fix = fix
