"""AGENTS.md and skills from a space: download, folders, and no file written outside the chosen folder."""
import httpx

from conftest import make_client
from sinapsi.__main__ import main

AGENTS = "<!-- From Sinapsi: space t, page agents, version v1. -->\n\n# Rules\n\nRun the tests.\n"
SKILLS = {"skills": [
    {"name": "deploy", "description": "Deploy to staging", "version": "v2", "files": ["SKILL.md", "references/checklist.md"]},
    {"name": "../evil", "description": "x", "version": "v", "files": ["SKILL.md"]},
    {"name": "tricky", "description": "x", "version": "v", "files": ["SKILL.md", "../../outside.md"]},
]}


def handler(req: httpx.Request) -> httpx.Response:
    p = req.url.path
    if p == "/api/v1/spaces/t/agents-md":
        if req.url.params.get("page") == "missing":
            return httpx.Response(404, json={"detail": "pagina inesistente: missing"})
        return httpx.Response(200, text=AGENTS, headers={"content-type": "text/markdown"})
    if p == "/api/v1/spaces/t/skills":
        return httpx.Response(200, json=SKILLS)
    if p.startswith("/api/v1/spaces/t/skills/"):
        return httpx.Response(200, text=f"file {p.rsplit('/skills/', 1)[1]}/{req.url.params.get('file')}\n")
    return httpx.Response(500, json={"detail": p})


def test_get_and_pull_agents_md(tmp_path):
    c = make_client(handler, space="t")
    assert c.get_agents_md() == AGENTS
    out = c.pull_agents_md(tmp_path / "AGENTS.md")
    assert out.read_text(encoding="utf-8") == AGENTS


def test_missing_page_is_page_not_found():
    import pytest
    from sinapsi import PageNotFoundError
    with pytest.raises(PageNotFoundError):
        make_client(handler, space="t").get_agents_md(page="missing")


def test_pull_skills_writes_only_inside_the_folder(tmp_path):
    c = make_client(handler, space="t")
    written = c.pull_skills(tmp_path / "skills")
    rel = sorted(str(p.relative_to(tmp_path / "skills")) for p in written)
    assert rel == ["deploy/SKILL.md", "deploy/references/checklist.md", "tricky/SKILL.md"]
    assert (tmp_path / "skills" / "deploy" / "SKILL.md").read_text() == "file deploy/SKILL.md\n"
    assert not (tmp_path / "outside.md").exists() and not (tmp_path / "evil").exists()


def test_command_line(tmp_path, monkeypatch):
    import sinapsi.__main__ as cli
    monkeypatch.setattr(cli, "Sinapsi", lambda space: make_client(handler, space=space))
    assert main(["agents-md", "--space", "t", "--out", str(tmp_path / "AGENTS.md")]) == 0
    assert (tmp_path / "AGENTS.md").read_text(encoding="utf-8") == AGENTS
    assert main(["skills", "--space", "t", "--dir", str(tmp_path / "s")]) == 0
    assert (tmp_path / "s" / "deploy" / "SKILL.md").exists()
