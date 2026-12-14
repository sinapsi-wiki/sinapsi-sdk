"""Synchronous client for Sinapsi.wiki."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit
from typing import Any, Callable, Dict, List, Optional, Sequence, Union

import httpx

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
from .models import (
    Answer,
    Page,
    PageHit,
    PublicWiki,
    SearchResponse,
    SearchResult,
    Source,
    Space,
    WriteResult,
)

DEFAULT_BASE_URL = "https://sinapsi.wiki"
__version__ = "0.1.4"
# The token never travels in clear text: plain http is allowed only towards this computer (tests, a local server).
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


def _clear_text_to_remote(base_url: str) -> bool:
    parts = urlsplit(base_url)
    return parts.scheme.lower() == "http" and (parts.hostname or "") not in _LOCAL_HOSTS


_HEADER = re.compile(
    r"\[chunk id=(?P<id>\S+) page=(?P<page>\S+)"
    r"(?: section=(?P<section>.*?))?"
    r"(?: date=(?P<date>\d{4}-\d{2}-\d{2}))?"
    r" via=(?P<via>\w+) weight=(?P<weight>[0-9.]+)\]"
)
_CURRENT_VERSION = re.compile(r"Versione attuale:\s*(\S+)")
# Agent Skills: 1-64 characters, lowercase letters, digits and single hyphens, no hyphen at either end.
_SKILL_NAME = re.compile(r"^[a-z0-9](?:[a-z0-9]|-(?!-)){0,62}[a-z0-9]$|^[a-z0-9]$")


def _detail(body: Any) -> str:
    if isinstance(body, dict) and "detail" in body:
        d = body["detail"]
        return d if isinstance(d, str) else json.dumps(d, ensure_ascii=False)
    if isinstance(body, str):
        return body
    return json.dumps(body, ensure_ascii=False) if body is not None else ""


class Sinapsi:
    """Client for the REST and MCP APIs.

    `token` defaults to the `SINAPSI_TOKEN` environment variable. Public-wiki methods never send it.
    `space` is the default private space for the methods that take a `space` argument.
    """

    def __init__(
        self,
        token: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: float = 30.0,
        space: Optional[str] = None,
        agent: Optional[str] = None,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self.token = token if token is not None else os.environ.get("SINAPSI_TOKEN") or None
        self.base_url = (base_url or os.environ.get("SINAPSI_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.space = space
        self.agent = agent
        # (spazio, pagina) -> ultima versione letta o scritta da questo client: write_page la manda da sola se non
        # ne passi una (0.1.1). Senza, il server con «leggi prima» rifiuterebbe una pagina letta via REST e scritta
        # via MCP, che per lui sono due sessioni diverse.
        self._versioni: Dict[tuple, str] = {}
        self._http = httpx.Client(timeout=timeout, transport=transport, headers={"User-Agent": f"sinapsi-python/{__version__}"})

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "Sinapsi":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # ------------------------------------------------------------------ plumbing

    def _space(self, space: Optional[str]) -> str:
        chosen = space or self.space
        if not chosen:
            raise ValueError("no space given: pass space=... or set it on the client")
        return chosen

    def _need_token(self) -> Dict[str, str]:
        if not self.token:
            raise AccessDeniedError("this call needs an account token: set SINAPSI_TOKEN or pass token=...")
        if _clear_text_to_remote(self.base_url):
            raise ConnectionFailedError(
                f"refusing to send the token in clear text to {self.base_url}: use https (http is allowed only for localhost)")
        return {"Authorization": f"Bearer {self.token}"}

    def _send(self, method: str, path: str, *, auth: bool, **kw: Any) -> httpx.Response:
        headers = self._need_token() if auth else {}
        try:
            resp = self._http.request(method, self.base_url + path, headers=headers, **kw)
        except httpx.TimeoutException as exc:
            raise ConnectionFailedError(f"timeout: {exc}") from exc
        except httpx.HTTPError as exc:
            raise ConnectionFailedError(f"network error: {exc}") from exc
        if resp.status_code >= 400:
            raise self._error(resp)
        return resp

    @staticmethod
    def _error(resp: httpx.Response) -> SinapsiError:
        try:
            body: Any = resp.json()
        except ValueError:
            body = resp.text
        msg = _detail(body) or f"HTTP {resp.status_code}"
        s = resp.status_code
        if s in (401, 403):
            return AccessDeniedError(msg, s, body)
        if s == 404:
            return NotFoundError(msg, s, body)
        if s == 402:
            return QuotaExceededError(msg, s, body)
        if s == 409:
            m = _CURRENT_VERSION.search(msg)
            return ConflictError(msg, current_version=m.group(1) if m else None, status=s, body=body)
        if s == 429:
            ra = resp.headers.get("Retry-After")
            try:
                retry = float(ra) if ra is not None else None
            except ValueError:
                retry = None
            return RateLimitedError(msg, retry_after=retry, body=body)
        if s in (400, 422):
            return InvalidRequestError(msg, s, body)
        if s >= 500:
            return ServerError(msg, s, body)
        return SinapsiError(msg, s, body)

    def _json(self, method: str, path: str, *, auth: bool = True, **kw: Any) -> Any:
        return self._send(method, path, auth=auth, **kw).json()

    def _mcp(self, tool: str, arguments: Dict[str, Any], auth: bool = True) -> str:
        """Call one MCP tool over Streamable HTTP and return its text."""
        args = {k: v for k, v in arguments.items() if v is not None}
        payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}}
        resp = self._mcp_post(payload, auth)
        text = resp.text
        if "application/json" not in resp.headers.get("content-type", "") and "data:" in text:
            lines = [ln[5:].strip() for ln in text.splitlines() if ln.startswith("data:")]
            text = lines[-1] if lines else text
        try:
            doc = json.loads(text)
        except ValueError as exc:
            raise ToolError("the MCP endpoint did not answer with JSON", resp.status_code, text[:200]) from exc
        if "error" in doc:
            err = doc["error"] or {}
            raise ToolError(str(err.get("message", "MCP error")), body=err)
        result = doc.get("result") or {}
        out = "".join(c.get("text", "") for c in result.get("content", []) if isinstance(c, dict))
        if result.get("isError"):
            raise self._tool_error(out)
        return out

    def _mcp_post(self, payload: Dict[str, Any], auth: bool) -> httpx.Response:
        headers = dict(self._need_token()) if auth else {}
        headers["Accept"] = "application/json, text/event-stream"
        try:
            resp = self._http.post(self.base_url + "/mcp/", json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            raise ConnectionFailedError(f"timeout: {exc}") from exc
        except httpx.HTTPError as exc:
            raise ConnectionFailedError(f"network error: {exc}") from exc
        if resp.status_code >= 400:
            raise self._error(resp)
        return resp

    @staticmethod
    def _tool_error(message: str) -> SinapsiError:
        low = message.lower()
        if any(w in low for w in ("non scrive", "non puoi", "permesso", "non hai", "solo chi gestisce", "serve 'espande'")):
            return AccessDeniedError(message)
        if "inesistente" in low:
            return PageNotFoundError(message)
        return ToolError(message)

    # ------------------------------------------------------------------ public wikis (no token)

    def list_public_wikis(self) -> List[PublicWiki]:
        """The catalogue of public wikis."""
        return [self._wiki(w) for w in self._json("GET", "/api/v1/public/wikis", auth=False)]

    @staticmethod
    def _wiki(w: Dict[str, Any]) -> PublicWiki:
        return PublicWiki(
            id=w.get("id", ""), name=w.get("name", ""), description=w.get("description", ""),
            lang=w.get("lang"), pages=w.get("pages"), tags=list(w.get("tags") or []), raw=w,
        )

    def get_public_wiki(self, wiki_id: str) -> PublicWiki:
        return self._wiki(self._json("GET", f"/api/v1/public/wikis/{wiki_id}", auth=False))

    def list_public_pages(self, wiki_id: str) -> List[PageHit]:
        return [self._hit(h) for h in self._json("GET", f"/api/v1/public/wikis/{wiki_id}/pages", auth=False)]

    def get_public_page(self, wiki_id: str, slug: str) -> Page:
        try:
            d = self._json("GET", f"/api/v1/public/wikis/{wiki_id}/pages/{slug}", auth=False)
        except NotFoundError as exc:
            raise PageNotFoundError(exc.message, exc.status, exc.body) from exc
        return Page(slug=d.get("slug", slug), title=d.get("title", ""), body=d.get("body", ""),
                    backlinks=list(d.get("backlinks") or []), raw=d)

    @staticmethod
    def _hit(h: Dict[str, Any]) -> PageHit:
        return PageHit(slug=h.get("slug", ""), title=h.get("title", ""), summary=h.get("summary", ""), raw=h)

    def search_public(self, wiki_id: str, query: str) -> List[PageHit]:
        """Pages of one public wiki that match `query`."""
        data = self._json("GET", f"/api/v1/public/wikis/{wiki_id}/search", auth=False, params={"q": query})
        return [self._hit(h) for h in data]

    def search_public_wikis(self, query: str) -> List[Dict[str, Any]]:
        """The wikis that match `query`, with their best pages. Returned as the server sends it."""
        return self._json("GET", "/api/v1/public/search", auth=False, params={"q": query})

    def search_all_public(self, query: str, wiki: Optional[str] = None) -> Any:
        """Site-wide page search across public wikis, optionally limited to one wiki."""
        params: Dict[str, str] = {"q": query}
        if wiki:
            params["wiki"] = wiki
        return self._json("GET", "/api/v1/public/cerca", auth=False, params=params)

    # ------------------------------------------------------------------ private spaces

    def list_spaces(self) -> List[Space]:
        """Your spaces."""
        out = []
        for s in self._json("GET", "/api/v1/spaces"):
            out.append(Space(id=s.get("id", ""), name=s.get("name", ""), role=s.get("role"), raw=s))
        return out

    def ask(self, question: str, space: Optional[str] = None) -> Answer:
        """Ask a space. Returns the answer with citations and frontier notes."""
        d = self._json("POST", f"/api/v1/spaces/{self._space(space)}/ask", json={"question": question})
        return Answer(answer=d.get("answer", ""), citations=list(d.get("citations") or []),
                      frontier=list(d.get("frontier") or []), raw=d)

    def search(self, query: str, space: Optional[str] = None, agent: Optional[str] = None) -> SearchResponse:
        """Search a private space with the MCP `search` tool. Returns whole sections."""
        text = self._mcp("search", {"query": query, "space": self._space(space), "agent": agent or self.agent})
        heads = list(_HEADER.finditer(text))
        results = []
        for i, m in enumerate(heads):
            end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
            results.append(SearchResult(
                chunk_id=m.group("id"), page=m.group("page"), section=m.group("section"),
                date=m.group("date"), via=m.group("via"), weight=float(m.group("weight")),
                text=text[m.end():end].strip(),
            ))
        return SearchResponse(results=results, raw=text)

    def get_page(self, slug: str, space: Optional[str] = None) -> Page:
        """A page of a private space, with the `version` to pass as `base_version` when writing."""
        try:
            d = self._json("GET", f"/api/v1/spaces/{self._space(space)}/pages/{slug}")
        except NotFoundError as exc:
            raise PageNotFoundError(exc.message, exc.status, exc.body) from exc
        page = Page(slug=d.get("slug", slug), title=d.get("title", slug), body=d.get("body", ""),
                    version=d.get("version"), backlinks=list(d.get("backlinks") or []), raw=d)
        if page.version:
            self._versioni[(self._space(space), slug)] = page.version
        return page

    def write_page(
        self,
        slug: str,
        title: str,
        content: str,
        base_version: Optional[str] = None,
        space: Optional[str] = None,
        sources: Optional[Sequence[Union[Source, Dict[str, str]]]] = None,
        publishable: Optional[bool] = None,
        agent: Optional[str] = None,
    ) -> WriteResult:
        """Write or update a page (role expand). Uses the MCP `write_page` tool, whose rejection
        carries `current_version` and `changed_sections_now_say`. Raises `ConflictError` when the
        page changed after `base_version`: nothing is written in that case."""
        wire = [s.to_wire() if isinstance(s, Source) else dict(s) for s in sources] if sources else None
        space_id = self._space(space)
        if base_version is None:  # la versione che questo client ha letto o scritto per ultima, se c'e'
            base_version = self._versioni.get((space_id, slug))
        text = self._mcp("write_page", {
            "slug": slug, "title": title, "content": content, "space": space_id,
            "sources": wire, "publishable": publishable, "base_version": base_version,
            "agent": agent or self.agent,
        })
        try:
            d = json.loads(text)
        except ValueError as exc:
            raise ToolError(text[:300] or "write_page returned no JSON") from exc
        if d.get("conflict"):
            raise ConflictError(
                d.get("reason", "the page changed after the version you started from"),
                current_version=d.get("current_version"),
                changed_sections_now_say=d.get("changed_sections_now_say"),
                fix=d.get("fix"), body=d,
            )
        if not d.get("accepted"):
            raise ToolError(d.get("reason") or d.get("error") or text[:300])
        if d.get("version"):
            self._versioni[(space_id, slug)] = d["version"]
        return WriteResult(space=d.get("space", space_id), slug=d.get("slug", slug), version=d.get("version"),
                           carried=int(d.get("carried", 0)), fresh=int(d.get("fresh", 0)),
                           retired=int(d.get("retired", 0)), raw=d)

    def update_page(
        self,
        slug: str,
        fn: Callable[[str], str],
        max_retries: int = 3,
        space: Optional[str] = None,
        agent: Optional[str] = None,
    ) -> WriteResult:
        """Read a page, apply `fn(text) -> new_text`, write with `base_version`. On a conflict,
        re-read the page and apply `fn` again, up to `max_retries` more times, then re-raise the
        `ConflictError`. If `fn` returns the text unchanged, nothing is written.

        `fn` may run more than once, so it must be safe to repeat. The page's title is kept.
        """
        attempts = 0
        while True:
            attempts += 1
            page = self.get_page(slug, space=space)
            new_text = fn(page.body)
            if new_text == page.body:
                return WriteResult(space=space or self.space, slug=slug, version=page.version,
                                   unchanged=True, attempts=attempts)
            try:
                result = self.write_page(slug, page.title, new_text, base_version=page.version,
                                         space=space, agent=agent)
            except ConflictError:
                if attempts > max_retries:
                    raise
                continue
            result.attempts = attempts
            return result

    def page_history(self, slug: str, version: Optional[int] = None, space: Optional[str] = None) -> Dict[str, Any]:
        """Earlier versions of a page, newest first. With `version=n`, the full text of that version."""
        params = {"n": version} if version else None
        return self._json("GET", f"/api/v1/spaces/{self._space(space)}/storia/{slug}", params=params)

    def confirm_use(
        self,
        chunk_ids: Sequence[str],
        worked: bool = True,
        correction: Optional[str] = None,
        space: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Record that cited sections held up (`worked=True`), or mark them wrong with a
        `correction` of 3 to 2,000 characters (`worked=False`, role expand)."""
        body: Dict[str, Any] = {"chunkIds": list(chunk_ids), "worked": worked}
        if correction is not None:
            body["correction"] = correction
        return self._json("POST", f"/api/v1/spaces/{self._space(space)}/confirm_use", json=body)

    def refute(self, chunk_ids: Sequence[str], correction: str, space: Optional[str] = None) -> Dict[str, Any]:
        """Mark sections as wrong. Same as `confirm_use(worked=False, correction=...)`. From someone
        who is not the owner the answer has `pending_review` and waits for approval."""
        return self.confirm_use(chunk_ids, worked=False, correction=correction, space=space)

    def news(self, space: Optional[str] = None, agent: Optional[str] = None) -> Dict[str, Any]:
        """What other readers changed since you last asked (MCP only)."""
        text = self._mcp("news", {"space": self._space(space), "agent": agent or self.agent})
        try:
            return json.loads(text)
        except ValueError:
            return {"raw": text}

    def quota(self) -> Dict[str, Any]:
        """Your plan's limits: `requestsPerMinute`, `historyDays`, `auditDays`."""
        return self._json("GET", "/api/v1/account/quota")

    # ------------------------------------------------------------------ event destinations

    def list_webhooks(self, space: Optional[str] = None) -> Dict[str, Any]:
        return self._json("GET", f"/api/v1/spaces/{self._space(space)}/webhooks")

    def add_webhook(
        self,
        url: str,
        space: Optional[str] = None,
        format: Optional[str] = None,
        events: Optional[Sequence[str]] = None,
        grouping: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Add a destination. For `standard` format the answer carries the signing `secret`, once."""
        body: Dict[str, Any] = {"url": url}
        if format:
            body["format"] = format
        if events:
            body["events"] = list(events)
        if grouping:
            body["grouping"] = grouping
        return self._json("POST", f"/api/v1/spaces/{self._space(space)}/webhooks", json=body)

    def test_webhook(self, webhook_id: str, space: Optional[str] = None) -> Dict[str, Any]:
        return self._json("POST", f"/api/v1/spaces/{self._space(space)}/webhooks/{webhook_id}/test")

    def remove_webhook(self, webhook_id: str, space: Optional[str] = None) -> Dict[str, Any]:
        return self._json("DELETE", f"/api/v1/spaces/{self._space(space)}/webhooks/{webhook_id}")

    # ------------------------------------------------------------------ AGENTS.md and skills

    def get_agents_md(self, space: Optional[str] = None, page: str = "agents") -> str:
        """The page `page` of a space (by default `agents`) as the text of an AGENTS.md file."""
        try:
            return self._send("GET", f"/api/v1/spaces/{self._space(space)}/agents-md", auth=True,
                              params={"page": page}).text
        except NotFoundError as exc:
            raise PageNotFoundError(exc.message, exc.status, exc.body) from exc

    def pull_agents_md(self, path: Union[str, Path] = "AGENTS.md", space: Optional[str] = None,
                       page: str = "agents") -> Path:
        """Write AGENTS.md from the space. The page in Sinapsi stays the one to edit."""
        target = Path(path)
        target.write_text(self.get_agents_md(space, page), encoding="utf-8")
        return target

    def list_skills(self, space: Optional[str] = None) -> List[Dict[str, Any]]:
        """The skills kept in a space (pages `skills/<name>`): name, description, version and files."""
        return list(self._json("GET", f"/api/v1/spaces/{self._space(space)}/skills").get("skills") or [])

    def get_skill_file(self, name: str, path: str = "SKILL.md", space: Optional[str] = None) -> str:
        """One file of a skill: `SKILL.md` or one of the extra `.md` files listed by list_skills."""
        return self._send("GET", f"/api/v1/spaces/{self._space(space)}/skills/{name}", auth=True, params={"file": path}).text

    def pull_skills(self, directory: Union[str, Path], space: Optional[str] = None) -> List[Path]:
        """Write every skill of the space into `directory/<name>/`, e.g. `.claude/skills` for Claude Code.
        Files outside `directory` are never written."""
        root = Path(directory).resolve()
        written: List[Path] = []
        for skill in self.list_skills(space):
            name = str(skill.get("name", ""))
            if not _SKILL_NAME.match(name):
                continue
            for rel in skill.get("files") or []:
                target = (root / name / str(rel)).resolve()
                if root / name not in target.parents:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(self.get_skill_file(name, str(rel), space), encoding="utf-8")
                written.append(target)
        return written
