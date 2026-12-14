"""Plain dataclasses for what the API returns. Every one keeps the full answer in `raw`."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class Space:
    id: str
    name: str
    role: Optional[str] = None
    raw: Dict[str, Any] = field(default_factory=dict)


@dataclass
class PublicWiki:
    id: str
    name: str
    description: str = ""
    lang: Optional[str] = None
    pages: Optional[int] = None
    tags: List[str] = field(default_factory=list)
    raw: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Page:
    slug: str
    title: str
    body: str
    version: Optional[str] = None
    backlinks: List[str] = field(default_factory=list)
    raw: Dict[str, Any] = field(default_factory=dict)


@dataclass
class PageHit:
    """One result of a public search: a page, not a section."""

    slug: str
    title: str
    summary: str = ""
    raw: Dict[str, Any] = field(default_factory=dict)


@dataclass
class SearchResult:
    """One section returned by a private-space search."""

    chunk_id: str
    page: str
    text: str
    section: Optional[str] = None
    date: Optional[str] = None
    via: Optional[str] = None
    weight: Optional[float] = None


@dataclass
class SearchResponse:
    results: List[SearchResult]
    raw: str


@dataclass
class Answer:
    """Answer of `ask`: text, citations and frontier notes."""

    answer: str
    citations: List[Dict[str, Any]]
    frontier: List[Dict[str, Any]]
    raw: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Source:
    """A source of a page. `read_on` is the date it was read, YYYY-MM-DD."""

    url: str
    read_on: Optional[str] = None
    note: Optional[str] = None

    def to_wire(self) -> Dict[str, str]:
        out = {"url": self.url}
        if self.read_on:
            out["letta_il"] = self.read_on
        if self.note:
            out["nota"] = self.note
        return out


@dataclass
class WriteResult:
    space: Optional[str]
    slug: str
    version: Optional[str]
    carried: int = 0
    fresh: int = 0
    retired: int = 0
    unchanged: bool = False
    attempts: int = 1
    raw: Dict[str, Any] = field(default_factory=dict)
