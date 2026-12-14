"""Verify and parse Sinapsi webhook messages (Standard Webhooks signature, HMAC-SHA256)."""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Union

DEFAULT_TOLERANCE_SECONDS = 300

PAGE_WRITTEN = "page.written"
SECTION_REFUTED = "section.refuted"
PAGE_RECHECK = "page.recheck"


class WebhookVerificationError(Exception):
    """The message is not authentic, is too old, or is malformed."""


@dataclass
class WebhookEvent:
    """One event. `data` holds the fields documented for `name`."""

    id: str
    name: str
    timestamp: str
    data: Dict[str, Any]
    cursor: Optional[str] = None
    raw: Dict[str, Any] = field(default_factory=dict)

    @property
    def space(self) -> Optional[str]:
        return self.data.get("space")

    @property
    def slug(self) -> Optional[str]:
        return self.data.get("slug")

    @property
    def by(self) -> Optional[str]:
        """A role (`owner`, `collaborator`, `shared link`, `Sinapsi`), never an email."""
        return self.data.get("by")


@dataclass
class PageWritten(WebhookEvent):
    @property
    def created(self) -> bool:
        return bool(self.data.get("created"))


@dataclass
class SectionRefuted(WebhookEvent):
    @property
    def sections(self) -> List[str]:
        return list(self.data.get("sections") or [])


@dataclass
class PageRecheck(WebhookEvent):
    @property
    def reason(self) -> Optional[str]:
        """`source` (a cited link is gone) or `news` (new sources on the subject)."""
        return self.data.get("reason")


@dataclass
class ControlMessage:
    """A body with a top-level `type`: `test`, `gap` or `terminated`. Not an event, discard it
    unless you want to react to it."""

    type: str
    raw: Dict[str, Any] = field(default_factory=dict)


_EVENT_CLASSES = {PAGE_WRITTEN: PageWritten, SECTION_REFUTED: SectionRefuted, PAGE_RECHECK: PageRecheck}

Secret = Union[str, Sequence[str]]


def _header(headers: Mapping[str, str], name: str) -> Optional[str]:
    getter = getattr(headers, "get", None)
    if getter is not None:
        value = getter(name)  # web frameworks give case-insensitive mappings
        if value is not None:
            return str(value)
    lowered = name.lower()
    for key in list(headers.keys()):
        if key.lower() == lowered:
            return str(headers[key])
    return None


def _decode_secret(secret: str) -> bytes:
    text = secret[len("whsec_"):] if secret.startswith("whsec_") else secret
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise WebhookVerificationError("the secret is not valid base64") from exc


def verify(
    secret: Secret,
    headers: Mapping[str, str],
    raw_body: Union[bytes, str],
    tolerance: int = DEFAULT_TOLERANCE_SECONDS,
    now: Optional[float] = None,
) -> None:
    """Check a message. Raises `WebhookVerificationError` unless it is valid.

    `secret` is the `whsec_...` string, or a list of them while a secret is being rotated.
    `raw_body` must be the bytes as received, before any JSON parsing.
    A message is rejected when its timestamp differs from `now` by more than `tolerance` seconds.
    """
    body = raw_body.encode("utf-8") if isinstance(raw_body, str) else raw_body
    msg_id = _header(headers, "webhook-id")
    msg_ts = _header(headers, "webhook-timestamp")
    msg_sig = _header(headers, "webhook-signature")
    if not msg_id or not msg_ts or not msg_sig:
        raise WebhookVerificationError("missing webhook-id, webhook-timestamp or webhook-signature")
    try:
        sent_at = int(msg_ts)
    except ValueError as exc:
        raise WebhookVerificationError("webhook-timestamp is not a number") from exc
    current = time.time() if now is None else now
    if abs(current - sent_at) > tolerance:
        raise WebhookVerificationError("timestamp outside the tolerance window")

    secrets = [secret] if isinstance(secret, str) else list(secret)
    if not secrets:
        raise WebhookVerificationError("no secret given")
    signed = f"{msg_id}.{msg_ts}.".encode("utf-8") + body
    candidates = [
        "v1," + base64.b64encode(hmac.new(_decode_secret(s), signed, hashlib.sha256).digest()).decode("ascii")
        for s in secrets
    ]
    matched = False
    for given in msg_sig.split():
        for expected in candidates:
            # Compare every pair, do not stop at the first match, to keep timing independent of the position.
            if hmac.compare_digest(expected.encode("ascii"), given.encode("utf-8", "replace")):
                matched = True
    if not matched:
        raise WebhookVerificationError("no signature matches")


def parse_event(raw_body: Union[bytes, str], webhook_id: Optional[str] = None) -> Union[WebhookEvent, ControlMessage]:
    """Parse a body that was already verified. Returns a `ControlMessage` for bodies with a
    top-level `type`, and an event otherwise."""
    try:
        doc = json.loads(raw_body)
    except ValueError as exc:
        raise WebhookVerificationError("body is not JSON") from exc
    if not isinstance(doc, dict):
        raise WebhookVerificationError("body is not a JSON object")
    if "type" in doc:
        return ControlMessage(type=str(doc["type"]), raw=doc)
    name = str(doc.get("name", ""))
    cls = _EVENT_CLASSES.get(name, WebhookEvent)
    return cls(
        id=str(doc.get("eventId") or webhook_id or ""),
        name=name,
        timestamp=str(doc.get("timestamp", "")),
        data=dict(doc.get("data") or {}),
        cursor=doc.get("cursor"),
        raw=doc,
    )


def construct_event(
    secret: Secret,
    headers: Mapping[str, str],
    raw_body: Union[bytes, str],
    tolerance: int = DEFAULT_TOLERANCE_SECONDS,
    now: Optional[float] = None,
) -> Union[WebhookEvent, ControlMessage]:
    """Verify, then parse. Check `isinstance(result, ControlMessage)` to discard test, gap and
    terminated messages. A repeated delivery has the same `id`: keep the ids you have seen."""
    verify(secret, headers, raw_body, tolerance=tolerance, now=now)
    return parse_event(raw_body, _header(headers, "webhook-id"))
