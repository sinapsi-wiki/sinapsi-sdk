import json
from typing import Any, Callable, Dict

import httpx
import pytest

from sinapsi import Sinapsi


def mcp_text(payload: Any, is_error: bool = False) -> Dict[str, Any]:
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": text}], "isError": is_error}}


def make_client(handler: Callable[[httpx.Request], httpx.Response], **kw: Any) -> Sinapsi:
    kw.setdefault("token", "test-credential")
    return Sinapsi(base_url="https://example.invalid", transport=httpx.MockTransport(handler), **kw)


@pytest.fixture
def factory():
    return make_client
