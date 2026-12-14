"""Client for Sinapsi.wiki, a product of Salesmart S.r.l."""
from .client import DEFAULT_BASE_URL, Sinapsi, __version__
from .errors import (
    AccessDeniedError,
    ConflictError,
    ConnectionFailedError,
    InvalidRequestError,
    NotFoundError,
    PageNotFoundError,
    QuotaExceededError,
    RateLimitedError,
    ServerError,
    SinapsiError,
    ToolError,
)
from .models import Answer, Page, PageHit, PublicWiki, SearchResponse, SearchResult, Source, Space, WriteResult
from .webhooks import (
    PAGE_RECHECK,
    PAGE_WRITTEN,
    SECTION_REFUTED,
    ControlMessage,
    PageRecheck,
    PageWritten,
    SectionRefuted,
    WebhookEvent,
    WebhookVerificationError,
    construct_event,
    parse_event,
    verify,
)

__all__ = [n for n in dir() if not n.startswith("_")]
