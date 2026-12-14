import json

import httpx
import pytest

from conftest import make_client, mcp_text
from sinapsi import (
    AccessDeniedError,
    ConflictError,
    NotFoundError,
    PageNotFoundError,
    QuotaExceededError,
    RateLimitedError,
    ServerError,
    Sinapsi,
    ToolError,
)


def test_token_from_env(monkeypatch):
    monkeypatch.setenv("SINAPSI_TOKEN", "from-env")
    assert Sinapsi().token == "from-env"
    assert Sinapsi(token="explicit").token == "explicit"


def test_default_base_url(monkeypatch):
    monkeypatch.delenv("SINAPSI_BASE_URL", raising=False)
    assert Sinapsi(token="x").base_url == "https://sinapsi.wiki"


def test_private_call_without_token_fails_before_network(monkeypatch):
    monkeypatch.delenv("SINAPSI_TOKEN", raising=False)
    def boom(req):
        raise AssertionError("no request expected")
    c = make_client(boom, token=None)
    with pytest.raises(AccessDeniedError):
        c.list_spaces()


def test_public_calls_send_no_authorization_header():
    seen = {}
    def handler(req):
        seen["auth"] = req.headers.get("authorization")
        seen["path"] = req.url.path
        return httpx.Response(200, json=[{"id": "geo", "name": "GEO", "pages": 75, "tags": ["a"]}])
    c = make_client(handler)
    wikis = c.list_public_wikis()
    assert wikis[0].id == "geo" and wikis[0].pages == 75
    assert seen == {"auth": None, "path": "/api/v1/public/wikis"}


def test_search_public_sends_query():
    def handler(req):
        assert req.url.path == "/api/v1/public/wikis/geo/search"
        assert req.url.params["q"] == "non-material damage"
        return httpx.Response(200, json=[{"slug": "overview", "title": "T", "summary": "S"}])
    hits = make_client(handler).search_public("geo", "non-material damage")
    assert hits[0].slug == "overview"


def test_list_spaces_sends_bearer():
    def handler(req):
        assert req.headers["authorization"] == "Bearer test-credential"
        return httpx.Response(200, json=[{"id": "s1", "name": "One", "role": "gestisce"}])
    assert make_client(handler).list_spaces()[0].role == "gestisce"


@pytest.mark.parametrize("status,exc", [(401, AccessDeniedError), (403, AccessDeniedError), (402, QuotaExceededError), (500, ServerError)])
def test_status_mapping(status, exc):
    c = make_client(lambda req: httpx.Response(status, json={"detail": "nope"}))
    with pytest.raises(exc) as info:
        c.list_spaces()
    assert info.value.status == status and "nope" in str(info.value)


def test_page_not_found():
    c = make_client(lambda req: httpx.Response(404, json={"detail": "pagina inesistente: x"}), space="s1")
    with pytest.raises(PageNotFoundError):
        c.get_page("x")
    with pytest.raises(NotFoundError):
        c.list_spaces()


def test_rate_limited_has_retry_after():
    c = make_client(lambda req: httpx.Response(429, json={"detail": "slow down"}, headers={"Retry-After": "12"}))
    with pytest.raises(RateLimitedError) as info:
        c.list_spaces()
    assert info.value.retry_after == 12.0


def test_rate_limited_without_header():
    c = make_client(lambda req: httpx.Response(429, json={"detail": "slow"}))
    with pytest.raises(RateLimitedError) as info:
        c.list_spaces()
    assert info.value.retry_after is None


def test_get_page_returns_version():
    c = make_client(lambda req: httpx.Response(200, json={"slug": "p", "title": "T", "body": "## A\n\nx", "version": "v1", "backlinks": ["q"]}), space="s1")
    p = c.get_page("p")
    assert (p.version, p.title, p.backlinks) == ("v1", "T", ["q"])


def test_confirm_and_refute_bodies():
    bodies = []
    def handler(req):
        bodies.append(json.loads(req.content))
        return httpx.Response(200, json={"ok": True, "bumped": 1})
    c = make_client(handler, space="s1")
    c.confirm_use(["a::0"])
    c.refute(["a::0"], "this is out of date")
    assert bodies[0] == {"chunkIds": ["a::0"], "worked": True}
    assert bodies[1] == {"chunkIds": ["a::0"], "worked": False, "correction": "this is out of date"}


def test_ask():
    c = make_client(lambda req: httpx.Response(200, json={"answer": "a", "citations": [{"chunkId": "x"}], "frontier": []}), space="s1")
    r = c.ask("what?")
    assert r.answer == "a" and r.citations[0]["chunkId"] == "x"


def test_search_parses_headers():
    text = (
        "[chunk id=countries/de::0 page=countries/de section=Tone of voice date=2026-12-01 via=rank weight=3]\nFirst text\n\n"
        "[chunk id=b::1 page=b via=graph weight=0]\nSecond"
    )
    def handler(req):
        body = json.loads(req.content)
        assert body["params"]["name"] == "search"
        assert body["params"]["arguments"] == {"query": "q", "space": "s1"}
        return httpx.Response(200, json=mcp_text(text))
    r = make_client(handler).search("q", space="s1")
    assert [x.chunk_id for x in r.results] == ["countries/de::0", "b::1"]
    assert r.results[0].section == "Tone of voice" and r.results[0].date == "2026-12-01"
    assert r.results[1].via == "graph" and r.results[1].text == "Second"


def test_mcp_tool_error_mapping():
    c = make_client(lambda req: httpx.Response(200, json=mcp_text("il ruolo 'interroga' non scrive: serve 'espande'", True)), space="s1")
    with pytest.raises(AccessDeniedError):
        c.write_page("p", "T", "x")
    c = make_client(lambda req: httpx.Response(200, json=mcp_text("qualcosa di strano", True)), space="s1")
    with pytest.raises(ToolError):
        c.write_page("p", "T", "x")


CONFLICT = {
    "accepted": False, "conflict": True, "reason": "the page changed",
    "current_version": "v2",
    "changed_sections_now_say": {"p::0": "Limit\nThe limit is 25 MB."},
    "fix": "get_page, merge, write_page with base_version=current_version",
}


def test_write_conflict_carries_fields():
    c = make_client(lambda req: httpx.Response(200, json=mcp_text(CONFLICT)), space="s1")
    with pytest.raises(ConflictError) as info:
        c.write_page("p", "T", "x", base_version="v1")
    e = info.value
    assert e.current_version == "v2"
    assert e.changed_sections_now_say == {"p::0": "Limit\nThe limit is 25 MB."}


class FakeSpace:
    """A one-page space with the documented version check, used through REST reads and MCP writes."""

    def __init__(self, conflicts_before_success=0):
        self.body = "## Limit\n\nThe limit is 50 MB."
        self.n = 1
        self.pending_conflicts = conflicts_before_success
        self.writes = []
        self.gets = 0

    def handler(self, req):
        if req.url.path.endswith("/pages/doc"):
            self.gets += 1
            return httpx.Response(200, json={"slug": "doc", "title": "Doc", "body": self.body, "version": f"v{self.n}"})
        call = json.loads(req.content)["params"]["arguments"]
        self.writes.append(call)
        if self.pending_conflicts:
            self.pending_conflicts -= 1
            # another agent changes the page in the meantime
            self.body = self.body.replace("50", "25") if "50" in self.body else self.body + "\n\nNote."
            self.n += 1
            return httpx.Response(200, json=mcp_text({**CONFLICT, "current_version": f"v{self.n}"}))
        if call.get("base_version") != f"v{self.n}":
            return httpx.Response(200, json=mcp_text({**CONFLICT, "current_version": f"v{self.n}"}))
        self.body = call["content"]
        self.n += 1
        return httpx.Response(200, json=mcp_text({"accepted": True, "space": "s1", "slug": "doc", "version": f"v{self.n}", "carried": 1, "fresh": 1, "retired": 0}))


def test_update_page_applies_fn_once_when_no_conflict():
    fake = FakeSpace()
    c = make_client(fake.handler, space="s1")
    r = c.update_page("doc", lambda t: t + "\n\nAdded.")
    assert r.version == "v2" and r.attempts == 1 and fake.writes[0]["base_version"] == "v1"
    assert fake.writes[0]["title"] == "Doc"


def test_update_page_retries_on_conflict_with_fresh_text():
    fake = FakeSpace(conflicts_before_success=1)
    seen = []
    def fn(text):
        seen.append(text)
        return text + "\n\nAdded."
    r = make_client(fake.handler, space="s1").update_page("doc", fn, max_retries=3)
    assert r.attempts == 2 and r.version == "v3"
    assert "50 MB" in seen[0] and "25 MB" in seen[1]
    assert fake.body.endswith("Added.") and "25 MB" in fake.body


def test_update_page_gives_up_after_max_retries():
    fake = FakeSpace(conflicts_before_success=10)
    with pytest.raises(ConflictError):
        make_client(fake.handler, space="s1").update_page("doc", lambda t: t + "!", max_retries=2)
    assert len(fake.writes) == 3


def test_update_page_zero_retries_raises_on_first_conflict():
    fake = FakeSpace(conflicts_before_success=1)
    with pytest.raises(ConflictError):
        make_client(fake.handler, space="s1").update_page("doc", lambda t: t + "!", max_retries=0)
    assert len(fake.writes) == 1


def test_update_page_unchanged_does_not_write():
    fake = FakeSpace()
    r = make_client(fake.handler, space="s1").update_page("doc", lambda t: t)
    assert r.unchanged and fake.writes == []


def test_sources_are_sent_with_documented_names():
    from sinapsi import Source
    got = {}
    def handler(req):
        got.update(json.loads(req.content)["params"]["arguments"])
        return httpx.Response(200, json=mcp_text({"accepted": True, "slug": "p", "version": "v9"}))
    make_client(handler, space="s1").write_page("p", "T", "x", sources=[Source("https://example.com", "2026-12-01", "n")], agent="a-1")
    assert got["sources"] == [{"url": "https://example.com", "letta_il": "2026-12-01", "nota": "n"}]
    assert got["agent"] == "a-1"


# ---- sicurezza (14/12/2026): il token non parte mai in chiaro verso un altro computer
import pytest as _pytest
from sinapsi import Sinapsi as _S
from sinapsi.errors import ConnectionFailedError as _CFE


@_pytest.mark.parametrize("url", ["http://sinapsi.wiki", "http://example.com:8080", "HTTP://evil.test"])
def test_token_never_sent_over_plain_http_to_remote(url):
    c = _S(token="t" * 24, base_url=url, space="s")
    with _pytest.raises(_CFE):
        c.list_spaces()


@_pytest.mark.parametrize("url", ["http://localhost:8001", "http://127.0.0.1:4205", "http://[::1]:9"])
def test_plain_http_allowed_for_this_computer(url):
    import httpx
    seen = {}
    def handler(req):
        seen["auth"] = req.headers.get("authorization")
        return httpx.Response(200, json=[])
    c = _S(token="t" * 24, base_url=url, transport=httpx.MockTransport(handler))
    c.list_spaces()
    assert seen["auth"] == "Bearer " + "t" * 24


# ---- 0.1.1: write_page manda da sola l'ultima versione letta o scritta (server con «leggi prima»)
def test_write_page_sends_the_version_read_with_get_page():
    import json as _json
    import httpx as _httpx
    inviate = []

    def handler(req):
        if req.method == "GET" and req.url.path.endswith("/pages/limite"):
            return _httpx.Response(200, json={"slug": "limite", "title": "Limite", "body": "x", "version": "v-letta"})
        if req.url.path == "/mcp/":
            args = _json.loads(req.content)["params"]["arguments"]
            inviate.append(args.get("base_version"))
            return _httpx.Response(200, json=mcp_text({"accepted": True, "slug": "limite", "version": "v-scritta"}))
        return _httpx.Response(404, json={"detail": "?"})

    c = make_client(handler, space="s")
    c.write_page("nuova", "Nuova", "testo")            # pagina mai vista: nessuna versione
    c.get_page("limite")
    c.write_page("limite", "Limite", "testo")          # letta: manda quella letta
    c.write_page("limite", "Limite", "testo 2")        # appena scritta: manda quella scritta
    c.write_page("limite", "Limite", "t", base_version="esplicita")  # quella passata vince sempre
    assert inviate == [None, "v-letta", "v-scritta", "esplicita"]
