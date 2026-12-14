import base64
import hashlib
import hmac
import json

import pytest

from sinapsi import (
    ControlMessage,
    PageRecheck,
    PageWritten,
    SectionRefuted,
    WebhookVerificationError,
    construct_event,
    verify,
)

KEY = bytes(range(24))
SECRET = "whsec_" + base64.b64encode(KEY).decode()
OLD_KEY = bytes(range(100, 124))
OLD_SECRET = "whsec_" + base64.b64encode(OLD_KEY).decode()
NOW = 1_800_000_000


def sign(key, msg_id, ts, body):
    mac = hmac.new(key, f"{msg_id}.{ts}.".encode() + body, hashlib.sha256).digest()
    return "v1," + base64.b64encode(mac).decode()


def make(body_obj, key=KEY, ts=NOW, msg_id="evt_1"):
    body = json.dumps(body_obj).encode()
    headers = {"Webhook-Id": msg_id, "Webhook-Timestamp": str(ts), "Webhook-Signature": sign(key, msg_id, ts, body)}
    return headers, body


def event(name, data):
    return {"eventId": "evt_1", "name": name, "timestamp": "2026-12-10T14:31:05+00:00", "data": data, "cursor": "c"}


def test_valid_page_written():
    h, b = make(event("page.written", {"space": "s", "slug": "piano", "by": "collaborator", "created": False, "at": "t"}))
    ev = construct_event(SECRET, h, b, now=NOW)
    assert isinstance(ev, PageWritten)
    assert (ev.space, ev.slug, ev.by, ev.created, ev.id, ev.cursor) == ("s", "piano", "collaborator", False, "evt_1", "c")


def test_section_refuted_and_recheck():
    h, b = make(event("section.refuted", {"space": "s", "slug": "p", "sections": ["p::0"], "by": "owner", "at": "t"}))
    ev = construct_event(SECRET, h, b, now=NOW)
    assert isinstance(ev, SectionRefuted) and ev.sections == ["p::0"]
    h, b = make(event("page.recheck", {"space": "s", "slug": "p", "reason": "source", "at": "t"}))
    ev = construct_event(SECRET, h, b, now=NOW)
    assert isinstance(ev, PageRecheck) and ev.reason == "source"


@pytest.mark.parametrize("kind", ["test", "gap", "terminated"])
def test_control_messages_are_recognised(kind):
    h, b = make({"type": kind})
    msg = construct_event(SECRET, h, b, now=NOW)
    assert isinstance(msg, ControlMessage) and msg.type == kind


def test_tampered_body_is_rejected():
    h, b = make(event("page.written", {"space": "s"}))
    with pytest.raises(WebhookVerificationError):
        verify(SECRET, h, b + b" ", now=NOW)


def test_wrong_secret_is_rejected():
    h, b = make(event("page.written", {}), key=OLD_KEY)
    with pytest.raises(WebhookVerificationError):
        verify(SECRET, h, b, now=NOW)


def test_expired_and_future_timestamps_are_rejected():
    h, b = make(event("page.written", {}), ts=NOW - 301)
    with pytest.raises(WebhookVerificationError, match="tolerance"):
        verify(SECRET, h, b, now=NOW)
    h, b = make(event("page.written", {}), ts=NOW + 301)
    with pytest.raises(WebhookVerificationError):
        verify(SECRET, h, b, now=NOW)
    h, b = make(event("page.written", {}), ts=NOW - 300)
    verify(SECRET, h, b, now=NOW)


def test_custom_tolerance():
    h, b = make(event("page.written", {}), ts=NOW - 50)
    with pytest.raises(WebhookVerificationError):
        verify(SECRET, h, b, tolerance=10, now=NOW)


def test_rotated_secret_either_works():
    for key in (KEY, OLD_KEY):
        h, b = make(event("page.written", {}), key=key)
        verify([SECRET, OLD_SECRET], h, b, now=NOW)


def test_multiple_signatures_in_header():
    h, b = make(event("page.written", {}))
    other = sign(OLD_KEY, "evt_1", NOW, b)
    h["Webhook-Signature"] = other + " " + h["Webhook-Signature"]
    verify(SECRET, h, b, now=NOW)
    h["Webhook-Signature"] = other + " v1,AAAA"
    with pytest.raises(WebhookVerificationError):
        verify(SECRET, h, b, now=NOW)


def test_missing_headers_and_bad_timestamp():
    h, b = make(event("page.written", {}))
    for name in ("Webhook-Id", "Webhook-Timestamp", "Webhook-Signature"):
        bad = {k: v for k, v in h.items() if k != name}
        with pytest.raises(WebhookVerificationError):
            verify(SECRET, bad, b, now=NOW)
    h["Webhook-Timestamp"] = "yesterday"
    with pytest.raises(WebhookVerificationError):
        verify(SECRET, h, b, now=NOW)


def test_header_names_are_case_insensitive():
    h, b = make(event("page.written", {}))
    verify(SECRET, {k.lower(): v for k, v in h.items()}, b, now=NOW)


def test_unknown_event_name_still_parses():
    h, b = make(event("page.moved", {"space": "s"}))
    ev = construct_event(SECRET, h, b, now=NOW)
    assert ev.name == "page.moved" and ev.space == "s"


def test_secret_without_prefix_and_text_body():
    h, b = make(event("page.written", {}))
    verify(base64.b64encode(KEY).decode(), h, b.decode(), now=NOW)
